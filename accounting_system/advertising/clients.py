"""Read advertising data, Lingxing reports and optional DBX ownership history."""
import os
from pathlib import Path
import sqlite3
import time
from urllib.error import HTTPError, URLError

from ..accounting import Accounting as AccountingClient
from ..http import get_json, required

LINGXING = "https://gw.lingxingerp.com/pb-newad-web/v2"
AD_TYPES = [
    ["sp"], ["sb", "PRODUCT_COLLECTION"], ["sbv", "AUTO_COLLECTION"],
    ["sb", "STORE_SPOTLIGHT"], ["sd"], ["sbv", "VIDEO"], ["sbv", "BRAND_VIDEO"], ["st"],
]
METRICS = ("sales", "spends")


class AdvertisingAccounting(AccountingClient):
    """Accounting client endpoints used by the advertising module."""

    def advertising(self, day):
        return list(self.pages("/erp/jt/ad/page", [
            ("currentDay", day), ("currentDay", day), ("showType", 0),
            ("sortField", "tacos"), ("sortOrder", "desc"),
        ]))


class Lingxing:
    def __init__(self):
        self.headers = {
            "auth-token": required("LINGXING_AUTH_TOKEN"),
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Origin": "https://www.lingxingerp.com",
            "Referer": "https://www.lingxingerp.com/",
            "x-ak-ad-page-name": "/amazon/",
            **{header: required(env) for header, env in {
                "x-ak-company-id": "LINGXING_COMPANY_ID", "x-ak-env-key": "LINGXING_ENV_KEY",
                "x-ak-uid": "LINGXING_UID", "x-ak-version": "LINGXING_VERSION", "x-ak-zid": "LINGXING_ZID",
            }.items()},
        }

    def request(self, path, body=None, *, default_currency=False):
        for attempt in range(3):
            try:
                result = get_json(LINGXING + path, self.headers, body)
                break
            except (HTTPError, URLError, TimeoutError) as exc:
                if attempt == 2 or isinstance(exc, HTTPError) and exc.code < 500 and exc.code != 429:
                    raise
                time.sleep(attempt + 1)
        if result.get("code") == 1 and result.get("success"):
            return result
        if default_currency and str(result.get("code")) == "140003" and "汇率" in str(result.get("message", result.get("msg", ""))):
            return self.request(path, {k: v for k, v in body.items() if k != "currency"})
        raise RuntimeError(f"领星接口 {path} 返回状态码 {result.get('code')}")

    def profiles(self):
        return self.request("/common/common_list/common_list/get_profile_list?is_with_report_date=1")["data"]

    def dashboard(self, profile, currency, dates):
        result = self.request("/ad_report/index/dashboard/daily_trend", {
            "profile_ids": [profile], "asin": [], "portfolio_id": [], "campaign_id": [],
            "report_date": dates, "currency": currency, "length": 5000,
            "fields": list(METRICS), "date_key": "day",
        })
        daily = result["data"]["daily"]
        return {day: {metric: daily[metric][i] for metric in METRICS} for i, day in enumerate(daily["key"])}

    def campaign(self, profile, currency, dates):
        result = self.request("/ad_report/profile/campaign/detail", {
            "length": 50, "page": 1, "report_date": dates, "ads_type": AD_TYPES,
            "profile_id": profile, "ads_strategy": [], "search_type": "campaign_name",
            "profile_ids": [profile], "currency": currency, "date_key": "day", "is_daily": 1, "record_key": "total",
        }, default_currency=True)
        if int(result.get("recordsFiltered") or 0) > 50:
            raise RuntimeError("广告活动日汇总返回超出单页限制")
        days = {}
        for row in result["data"]:
            day = row.get("date_day") or row.get("key")
            if day:
                if day in days:
                    raise RuntimeError("广告活动返回了重复日期")
                days[day] = {metric: row.get(metric) for metric in METRICS}
        return days


def ownership_history(store_ids, connection_name):
    app = Path(os.environ["APPDATA"]) / "com.dbx.app"
    with sqlite3.connect((app / "dbx.db").as_uri() + "?mode=ro", uri=True) as db:
        connection = db.execute("SELECT id FROM connections WHERE json_extract(config_json, '$.name') = ?",
                                (connection_name,)).fetchone()
    if not connection:
        raise ValueError(f"DBX 找不到连接 {connection_name}")
    port = int((app / "mcp-bridge-port").read_text().strip())
    rows = []
    ids = sorted({int(sid) for sid in store_ids})
    for i in range(0, len(ids), 300):
        group = ",".join(map(str, ids[i:i + 300]))
        sql = f"""SELECT sid,user_id,create_time,update_time,deleted+0 AS deleted
            FROM jt_user_seller WHERE sid IN ({group}) ORDER BY sid,create_time,id"""
        result = get_json(f"http://127.0.0.1:{port}/data/execute-query", body={
            "connection_id": connection[0], "connection_name": connection_name, "database": "jt",
            "sql": sql, "query": sql, "max_rows": 6000,
        })
        if result.get("error") or result.get("truncated") or result.get("has_more"):
            raise RuntimeError("DBX 店铺历史查询失败或返回不完整")
        rows.extend(dict(zip(result["columns"], row, strict=True)) for row in result["rows"])
    return rows
