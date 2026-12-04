"""Command-line advertising reconciliation, using Decimal and original station currencies."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
import sys
import unicodedata

from ..config import load_env
from .clients import AdvertisingAccounting, Lingxing, METRICS, ownership_history
from .report import amount, missing_spend_sources, render

CURRENCY = dict(zip("US CA MX AU BR UK GB PL SE JP AE EG HK IN KR ID MY NZ PH SA SG TH TR VN".split(),
                    "USD CAD MXN AUD BRL GBP GBP PLN SEK JPY AED EGP HKD INR KRW IDR MYR NZD PHP SAR SGD THB TRY VND".split(), strict=True))
CURRENCY.update(dict.fromkeys("DE FR IT ES NL BE IE AT FI GR PT LU".split(), "EUR"))


def norm(value):
    return "".join(unicodedata.normalize("NFKC", value or "").split()).casefold()


def money(value):
    return Decimal(str(value).replace(",", "")) if value not in ("", None) else None


def total(values):
    known = [value for value in values if value is not None]
    return sum(known, Decimal(0)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP) if known else None


def build_catalog(users, profiles, history):
    shops = {}
    current = defaultdict(set)
    for user in users:
        uid = str(user["id"])
        for sid, label in zip(user.get("shellerIds") or [], user.get("shellerNames") or [], strict=True):
            sid = str(sid)
            shops[sid] = label
            current[sid].add(uid)
    by_sid, by_alias = defaultdict(list), defaultdict(list)
    for row in profiles:
        if row.get("sid") is not None:
            sid = str(row["sid"])
            by_sid[sid].append(row)
            if sid in history:
                shops.setdefault(sid, row["alias"])
        if row.get("alias"):
            by_alias[norm(row["alias"])].append(row)
    catalog = {}
    for sid, label in shops.items():
        ids = by_sid[sid]
        aliases = by_alias[norm(label)] if label else []
        if len(ids) > 1 or (not ids and len(aliases) > 1) or (ids and aliases and ids[0] not in aliases):
            catalog[sid] = {"label": label or "—", "issue": "编号或名称冲突"}
            continue
        profile = next(iter(ids or aliases), None)
        if not profile:
            catalog[sid] = {"label": label or "—", "issue": "未匹配领星亚马逊站点"}
            continue
        catalog[sid] = {"label": label or profile["alias"], "profile": str(profile["profile_id"]),
                        "currency": CURRENCY.get(profile["country"])}
    occurrences = Counter(s["profile"] for s in catalog.values() if "profile" in s)
    for sid, store in catalog.items():
        if "profile" in store and occurrences[store["profile"]] > 1:
            catalog[sid] = {"label": store["label"], "issue": "同一领星 Profile 匹配了多个会计店铺"}
    return catalog, current


def historical_owner(history, day, current_owners=()):
    """Use assignments at the start of the day, and fill closed reassignment gaps."""
    cutoff = day + " 00:00:00"
    usable = [r for r in history if r["create_time"] and (
        str(r["deleted"]) == "0" or (r["update_time"] or "") > r["create_time"]
    )]
    active_records = [r for r in usable if r["create_time"] < cutoff and
                      (str(r["deleted"]) == "0" or r["update_time"] >= cutoff)]
    active = {str(r["user_id"]) for r in active_records}
    if len(active) == 1:
        return active.pop(), ""
    if active:
        last_start = max(r["create_time"] for r in active_records)
        newest = {str(r["user_id"]) for r in active_records if r["create_time"] == last_start}
        if len(newest) == 1 and newest == set(current_owners):
            return next(iter(newest)), "最新有效关联与会计当前负责人一致"
        return "0", "多个历史负责人"
    later = [r for r in usable if r["create_time"] >= cutoff]
    next_at = min((r["create_time"] for r in later), default=None)
    next_owners = {str(r["user_id"]) for r in later if r["create_time"] == next_at}
    if any(str(r["deleted"]) == "1" and r["update_time"] < cutoff for r in usable):
        if len(next_owners) == 1:
            return next(iter(next_owners)), "按重新分配回填"
        if next_owners:
            return "0", "重新分配归属冲突"
    if next_owners and len(later) == len(usable):
        if len(next_owners) == 1:
            return next(iter(next_owners)), "首次绑定前业绩归属首任负责人"
        return "0", "首次绑定归属冲突"
    return "0", ""


def find_owner_id(names, owner_name):
    target = norm(owner_name)
    matches = [uid for uid, name in names.items() if target and norm(name) == target]
    if not matches:
        raise ValueError(f"未找到负责人“{owner_name}”，请核对姓名或使用 --owner-id")
    if len(matches) > 1:
        raise ValueError(f"负责人“{owner_name}”有重名，请使用 --owner-id 指定 ID（{'、'.join(matches)}）")
    return matches[0]


def reconcile(args):
    days = [(args.start + timedelta(days=i)).isoformat()
            for i in range((args.end - args.start).days + 1)]
    rates = json.loads(args.rates.read_text(encoding="utf-8"), parse_float=str)
    account = AdvertisingAccounting()
    users = account.owners()
    names = {str(u["id"]): u.get("nickname") for u in users}
    owner_id = find_owner_id(names, args.owner) if args.owner is not None else args.owner_id
    suffix = f"_负责人{owner_id}" if owner_id is not None else ""
    output = args.output or args.reports_dir / f"广告数据对账_{args.start}_{args.end}{suffix}.html"
    lingxing = Lingxing()
    profiles = lingxing.profiles()
    history = defaultdict(list)
    if args.ownership == "historical":
        sids = {str(row["sid"]) for row in profiles if str(row.get("sid")).isdigit()}
        sids.update(str(sid) for user in users for sid in user.get("shellerIds") or [])
        for row in ownership_history(sids, args.dbx_connection):
            if row["user_id"] not in (None, "0", 0):
                history[str(row["sid"])].append(row)
    catalog, current = build_catalog(users, profiles, history)
    assignments = defaultdict(lambda: defaultdict(list))
    for sid in catalog:
        for day in days:
            if args.ownership == "historical":
                uid, issue = historical_owner(history.get(sid, ()), day, current[sid])
            else:
                owner_set = current[sid]
                uid = next(iter(owner_set)) if len(owner_set) == 1 else "0"
                issue = "多个当前负责人" if len(owner_set) > 1 else ""
            if owner_id is None or uid == owner_id:
                assignments[day][uid].append((sid, issue))
    selected = {sid for day in assignments.values() for s in day.values() for sid, _ in s}
    ready = {sid: catalog[sid] for sid in selected if catalog[sid].get("profile") and catalog[sid].get("currency")}
    for currency in {s["currency"] for s in ready.values()}:
        for month in {day[:7] for day in days}:
            rate = money(rates.get(month, {}).get(currency))
            if rate is None or rate <= 0:
                raise ValueError(f"缺少 {month} 的 {currency}→CNY 汇率")

    date_range = f"{days[0]} - {days[-1]}"
    last_day = days[-1]
    confirm_latest = owner_id is not None and len(days) > 1

    def fetch(sid):
        shop = ready[sid]
        results = {}
        for source, get in (("dashboard", lingxing.dashboard), ("campaign", lingxing.campaign)):
            try:
                daily = get(shop["profile"], shop["currency"], date_range)
                results[source] = daily
                if confirm_latest:
                    last_values = [money(daily.get(last_day, {}).get(metric)) for metric in METRICS]
                    if 0 in last_values and all(value in (None, 0) for value in last_values):
                        # Lingxing may fill the last day of a range with zeroes when the single-day amounts are null.
                        del daily[last_day]
                        confirmed = get(shop["profile"], shop["currency"], f"{last_day} - {last_day}")
                        if last_day in confirmed:
                            daily[last_day] = confirmed[last_day]
            except (OSError, RuntimeError, ValueError, KeyError) as exc:
                results[source + "_error"] = str(exc)
        return sid, results

    print(f"读取 {len(days)} 天会计数据，查询 {len(ready)} 家领星店铺", flush=True)
    account_rows, shop_rows = {}, {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        shop_jobs = [pool.submit(fetch, sid) for sid in sorted(ready)]
        for day in days:
            for row in account.advertising(day):
                uid = str(row.get("userId") or "0")
                if owner_id is not None and uid != owner_id:
                    continue
                if (day, uid) in account_rows:
                    raise ValueError(f"会计同日负责人重复 {day} / {uid}")
                account_rows[day, uid] = row
        for i, job in enumerate(shop_jobs, 1):
            sid, result = job.result()
            shop_rows[sid] = result
            if i % 100 == 0:
                print(f"已读取 {i}/{len(shop_jobs)} 家店铺", flush=True)
    rows = []
    for day in days:
        uids = ({owner_id} if owner_id is not None
                else set(assignments[day]) | {uid for d, uid in account_rows if d == day})
        for uid in sorted(uids, key=int):
            account_row = account_rows.get((day, uid), {})
            detail = []
            for sid, assignment_note in assignments[day][uid]:
                shop = catalog[sid]
                result = shop_rows.get(sid, {})
                if assignment_note in {"多个历史负责人", "多个当前负责人", "重新分配归属冲突", "首次绑定归属冲突"}:
                    result = {}
                values, native = {}, {}
                for source in ("dashboard", "campaign"):
                    for metric in METRICS:
                        value = money(result.get(source, {}).get(day, {}).get(metric))
                        native[source, metric] = value
                        if value is not None:
                            value *= Decimal(str(rates[day[:7]][shop["currency"]]))
                        values[source, metric] = value
                status = shop.get("issue") or ("站点币种未配置" if not shop.get("currency") else "")
                errors = [result[key] for key in ("dashboard_error", "campaign_error") if key in result]
                if owner_id is not None and sid in ready and not errors and all(v is None for v in values.values()):
                    status = "两项领星接口均未返回该日金额"
                detail.append({"sid": sid, "label": shop["label"], "values": values,
                               "currency": shop.get("currency"), "native": native,
                               "note": "；".join(filter(None, [assignment_note, status, *errors]))})
            metrics, deltas = {}, {}
            for metric, key in zip(METRICS, ("adSales", "adCostRmb"), strict=True):
                dash, act = (total(s["values"][source, metric] for s in detail) for source in ("dashboard", "campaign"))
                amt = money(account_row.get(key))
                if amt is None:
                    amt = money(account_row.get("netSaleRmb" if metric == "sales" else key))
                metrics[metric] = (dash, act, amt)
                baseline = act if args.difference == "campaign" else dash
                deltas[metric] = baseline - amt if uid != "0" and baseline is not None and amt is not None else None
            if owner_id is not None or account_row or any(v is not None for values in metrics.values() for v in values):
                rows.append({"date": day, "uid": uid, "name": account_row.get("username") or names.get(uid)
                             or ("未分配" if uid == "0" else f"负责人 {uid}"),
                             "metrics": metrics, "deltas": deltas, "shops": detail})
    errors = sum("dashboard_error" in v or "campaign_error" in v for v in shop_rows.values())
    render(output, days, rows, len(ready), errors, args.ownership, args.difference)
    if owner_id is not None:
        print(f"{rows[0]['name']}（ID {owner_id}）逐日广告花费（人民币）")
        print("日期        仪表盘 / 广告活动 / 会计系统")
        for row in rows:
            values = row["metrics"]["spends"]
            missing = missing_spend_sources(values)
            note = f"（{'、'.join(missing)}未返回花费）" if missing else ""
            print(f"{row['date']}  {' / '.join(amount(value) for value in values)}{note}")
    print(f"报告 {output.resolve()}，负责人日记录 {len(rows)} 条，取数有失败的店铺 {errors} 家", flush=True)
    return 2 if errors else 0


def add_arguments(parser, *, env=Path(".env"), rates=Path("rates.example.json"), reports=Path("reports")):
    parser.add_argument("--from", "--date", dest="start", type=date.fromisoformat, required=True,
                        help="单日或起始日期，格式 YYYY-MM-DD")
    parser.add_argument("--to", dest="end", type=date.fromisoformat, help="结束日期，包含当天")
    parser.add_argument("--env", type=Path, default=env)
    parser.add_argument("--rates", type=Path, default=rates)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--ownership", choices=("historical", "current"), default="historical")
    parser.add_argument("--difference", choices=("dashboard", "campaign"), default="campaign")
    parser.add_argument("--dbx-connection", default="prod-jt")
    owner = parser.add_mutually_exclusive_group()
    owner.add_argument("--owner", help="会计系统负责人姓名，按完整姓名匹配")
    owner.add_argument("--owner-id", help="会计系统负责人 ID，0 表示未分配")
    parser.add_argument("--workers", type=int, default=8)
    parser.set_defaults(reports_dir=reports)


def run(args, parser):
    args.end = args.end or args.start
    if not 0 <= (args.end - args.start).days <= 30:
        parser.error("每次支持 1 至 31 天")
    if not 1 <= args.workers <= 12:
        parser.error("--workers 需为 1 至 12")
    if args.owner_id is not None and (not args.owner_id.isascii() or not args.owner_id.isdecimal()):
        parser.error("--owner-id 应为数字")
    if args.owner_id is not None:
        args.owner_id = args.owner_id.lstrip("0") or "0"
    try:
        load_env(args.env)
        return reconcile(args)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f"对账失败：{exc}", file=sys.stderr)
        return 1


def main(argv=None):
    parser = argparse.ArgumentParser(description="领星与经营会计广告对账")
    add_arguments(parser)
    return run(parser.parse_args(argv), parser)


if __name__ == "__main__":
    raise SystemExit(main())
