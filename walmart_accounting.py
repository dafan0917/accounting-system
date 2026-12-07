"""Command-line query across the accounting system's Walmart modules."""
from datetime import date
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from advertising.walmart import ad_statistics
from common.accounting import ACCOUNT, Accounting
from common.config import load_env
from finance_management.walmart.accounting import settlements
from order_management.walmart.orders.accounting import orders
from profit_management.walmart.accounting import profits
from refund_details.walmart.accounting import refunds


BASE_URL = "http://47.120.20.36:81/admin-api"


def connect():
    base_url = os.environ.get("WALMART_ACCOUNTING_BASE_URL") or BASE_URL
    if urlsplit(base_url).hostname == urlsplit(ACCOUNT).hostname:
        raise ValueError("沃尔玛会计取数请配置测试环境地址")
    return Accounting(base_url=base_url, credentials_prefix="WALMART_ACCOUNTING_")


def add_arguments(parser, *, env, reports):
    parser.add_argument("--from", dest="start", type=date.fromisoformat, help="业务起始日期 YYYY-MM-DD")
    parser.add_argument("--to", dest="end", type=date.fromisoformat, help="业务结束日期，默认与起始日相同")
    parser.add_argument("--month", help="结算月份 YYYY-MM")
    parser.add_argument("--env", type=Path, default=env)
    parser.add_argument("--output", type=Path, help="JSON 文件路径")
    parser.set_defaults(walmart_accounting_reports=reports)


def run(args, parser):
    if not args.start and (args.end or not args.month):
        parser.error("请传入 --from 查询业务数据，或传入 --month 查询月度结算")
    end = args.end or args.start
    if args.start and end < args.start:
        parser.error("结束日期不能早于起始日期")
    if args.month and not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", args.month):
        parser.error("结算月份格式须为 YYYY-MM")
    try:
        load_env(args.env)
        client = connect()
        result = {}
        periods = []
        if args.start:
            result.update(startDate=args.start.isoformat(), endDate=end.isoformat())
            result["orders"] = orders(client, args.start, end)
            result.update(profits(client, args.start, end))
            result["advertising"] = ad_statistics(client, args.start, end)
            result["refunds"] = refunds(client, args.start, end)
            periods.extend((args.start.isoformat(), end.isoformat()))
        if args.month:
            result["settlementMonth"] = args.month
            result.update(settlements(client, args.month))
            periods.append(args.month)
        path = args.output or args.walmart_accounting_reports / f"会计系统沃尔玛_{'_'.join(periods)}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
        print(f"会计系统沃尔玛取数失败：{exc}", file=sys.stderr)
        return 1
    print(f"会计系统沃尔玛数据已保存到 {path.resolve()}")
    return 0
