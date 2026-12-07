"""Sync accounting exchange rates and load rates by business month."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from .accounting import Accounting
from .config import load_env


def parse_month(value):
    try:
        month = date.fromisoformat(f"{value}-01").isoformat()[:7]
    except ValueError:
        month = None
    if month is None or month != value:
        raise ValueError("汇率月份格式应为 YYYY-MM")
    return month


def synced_path(directory, month):
    return directory / f"{month}.local.json"


def load_rates(explicit, reference, synced, months):
    path = explicit or reference
    rates = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=str)
    if explicit is None and synced is not None:
        for month in months:
            path = synced_path(synced, month)
            if path.is_file():
                rates.setdefault(month, {}).update(json.loads(path.read_text(encoding="utf-8"), parse_float=str))
    return rates


def collect_rates(rows, month):
    rates = {}
    for row in rows:
        business_month = parse_month(row["month"])
        if month is not None and business_month != month:
            continue
        currency = str(row["code"]).strip().upper()
        if not (len(currency) == 3 and currency.isascii() and currency.isalpha()):
            raise ValueError(f"{business_month} 的币种代码无效")
        try:
            rate = Decimal(str(row.get("myRate")))
        except InvalidOperation as exc:
            raise ValueError(f"{business_month} {currency} 缺少有效的我的汇率（myRate）") from exc
        if not rate.is_finite() or rate <= 0:
            raise ValueError(f"{business_month} {currency} 的我的汇率（myRate）应为正数")
        monthly = rates.setdefault(business_month, {})
        if currency in monthly and Decimal(monthly[currency]) != rate:
            raise ValueError(f"{business_month} {currency} 返回了不同的我的汇率（myRate）")
        monthly[currency] = format(rate, "f")
    return rates


def fetch_rates(account, month):
    current = list(account.pages("/erp/jt/exchange-rate/page", page_size=30))
    latest = collect_rates(current, month)
    if month is not None and current and all(row["month"] == month for row in current):
        return latest

    def history(parent):
        rate_id = parent["id"]
        children = list(account.pages("/erp/jt/rate-month/page", [("rateId", rate_id)], page_size=10))
        if any(str(row["rateId"]) != str(rate_id) or row["code"] != parent["code"] for row in children):
            raise ValueError(f"汇率详情与列表币种或 ID 不一致（rateId {rate_id}）")
        return children

    with ThreadPoolExecutor(max_workers=6) as pool:
        historical = collect_rates((row for group in pool.map(history, current) for row in group), month)
    for business_month, currencies in latest.items():
        historical.setdefault(business_month, {}).update(currencies)
    return historical


def save_rates(directory, rates):
    directory.mkdir(parents=True, exist_ok=True)
    for month, values in sorted(rates.items()):
        path = synced_path(directory, month)
        temp = NamedTemporaryFile(dir=directory, suffix=".tmp", delete=False, mode="w", encoding="utf-8")
        temp_path = Path(temp.name)
        try:
            with temp:
                json.dump(values, temp, ensure_ascii=False, indent=2, sort_keys=True)
                temp.write("\n")
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)
        print(f"{month}：已同步 {len(values)} 个币种，保存至 {path}")


def add_arguments(parser, *, env, directory):
    parser.add_argument("--month", help="指定生效月份，格式 YYYY-MM。默认同步当前和可查询的历史月份")
    parser.add_argument("--env", type=Path, default=env)
    parser.set_defaults(rates_directory=directory)


def run(args, parser):
    try:
        month = parse_month(args.month) if args.month is not None else None
    except ValueError as exc:
        parser.error(str(exc))
    try:
        load_env(args.env)
        rates = fetch_rates(Accounting(), month)
        if not rates:
            print(f"会计接口未返回{' ' + month if month else ''}汇率，现有配置保留。", file=sys.stderr)
            return 1
        save_rates(args.rates_directory, rates)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(f"汇率同步失败：{exc}", file=sys.stderr)
        return 1
    return 0
