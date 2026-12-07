"""Fetch Lingxing WFS cost valuation records for a selected date range."""
from datetime import date
import json
from pathlib import Path
import sys

from common.config import load_env
from common.http import get_json
from common.lingxing import lingxing_headers


URL = "https://gw.lingxingerp.com/cepf-cost-web/cepf/valuation/detail"
PAGE_SIZE = 200


class LingxingWfsCost:
    def __init__(self):
        self.headers = lingxing_headers()

    def valuation(self, start, end):
        if start > end:
            raise ValueError("结束日期不能早于起始日期")
        body = {
            "dateType": 0, "startDate": start.isoformat(), "endDate": end.isoformat(),
            "sidList": [], "businessType": [], "costSource": [], "costZeroType": 0,
            "businessNumber": "", "businessNumberList": [], "orderNumber": "", "orderNumberList": [],
            "searchField": "gtin", "searchValue": "", "searchValueList": [],
            "length": PAGE_SIZE, "sortType": "desc", "sortField": "dateLocal", "req_time_sequence": "3",
        }
        records = []
        total = None
        detail = None
        while total is None or len(records) < total:
            offset = len(records)
            response = get_json(URL, self.headers, {**body, "offset": offset})
            if response.get("code") != 1 or not response.get("success"):
                raise RuntimeError(f"领星 WFS 成本计价接口返回状态码 {response.get('code')}")
            data = response["data"]
            page = data["page"]
            rows = page["records"]
            count = page["total"]
            if total is None:
                total = count
                detail = data.get("detail")
            if (not isinstance(rows, list) or type(count) is not int or count != total or count < 0
                    or (count and page["current"] != offset // PAGE_SIZE + 1)
                    or len(rows) != min(PAGE_SIZE, count - offset)):
                raise RuntimeError("领星 WFS 成本计价分页结果异常，未保存不完整数据")
            records.extend(rows)
        return {"startDate": body["startDate"], "endDate": body["endDate"],
                "detail": detail, "total": total, "records": records}


def add_arguments(parser, *, env, reports):
    parser.add_argument("--from", dest="start", type=date.fromisoformat, required=True, help="起始日期 YYYY-MM-DD")
    parser.add_argument("--to", dest="end", type=date.fromisoformat, required=True, help="结束日期 YYYY-MM-DD")
    parser.add_argument("--env", type=Path, default=env)
    parser.add_argument("--output", type=Path, help="JSON 文件路径")
    parser.set_defaults(wfs_reports=reports)


def run(args, parser):
    if args.start > args.end:
        parser.error("结束日期不能早于起始日期")
    try:
        load_env(args.env)
        result = LingxingWfsCost().valuation(args.start, args.end)
        output = args.output or args.wfs_reports / f"WFS成本计价_{args.start}_{args.end}.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
        print(f"领星 WFS 成本计价取数失败：{exc}", file=sys.stderr)
        return 1
    print(f"领星 WFS 成本计价 {result['total']} 条，已保存到 {output.resolve()}")
    return 0
