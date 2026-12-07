"""Read Walmart onsite advertising spend from Lingxing."""
from decimal import Decimal, InvalidOperation
import os

from common.http import get_json
from common.lingxing import lingxing_headers
from common.walmart import SellerCenterError


URL = "https://gw.lingxingerp.com/ads-walmart-web/report/campaign/all/list"
ORIGIN = "https://ads.lingxing.com"
PREFIX = "LINGXING_WALMART_ADS_"
PAGE_SIZE = 25
CAMPAIGN_TYPES = ("sponsoredProducts-manual", "sponsoredProducts-auto", "sba", "video")


class WalmartOnsiteAdSpend:
    def __init__(self, *, transport=get_json):
        self.transport = transport
        prefix = PREFIX if os.environ.get(PREFIX + "AUTH_TOKEN") else "LINGXING_"
        self.headers = {**lingxing_headers(prefix), "Origin": ORIGIN, "Referer": ORIGIN + "/",
                        "AK-Client-Type": "web", "X-AK-Request-Source": "erp", "Accept-Language": "zh-CN"}

    def spend(self, advertiser_id, start, end):
        if advertiser_id <= 0 or start > end:
            raise ValueError("站内广告须提供有效的广告主 ID 和日期区间")
        start_text, end_text = start.isoformat(), end.isoformat()
        filters = {
            "reportFieldFilter": {}, "day": 14, "campaignType": list(CAMPAIGN_TYPES),
            "advertiserIds": [str(advertiser_id)], "adDatePicker": [start_text, end_text],
            "orderField": "adSpend", "orderType": "desc", "campaignIds": [], "adGroupIds": [],
            "startDate": start_text, "endDate": end_text, "pageSize": PAGE_SIZE, "enableComparison": False,
        }
        result = self.transport(URL, self.headers, {**filters, "pageNum": 1})
        if not isinstance(result, dict) or result.get("success") is not True or result.get("code") != 1:
            code = result.get("code") if isinstance(result, dict) else None
            raise SellerCenterError(f"领星沃尔玛站内广告接口返回失败（状态码 {code}）")
        try:
            rows = result["data"]["list"]
            summary = next((row for row in rows if row.get("campaignId") is None
                            and row.get("advertiserId") is None), {})
            raw_amount = summary.get("adSpend")
            amount = Decimal(str(raw_amount)) if raw_amount is not None else None
        except (AttributeError, InvalidOperation, KeyError, TypeError) as exc:
            raise SellerCenterError("领星站内广告汇总花费格式异常") from exc
        if amount is not None and not amount.is_finite():
            raise SellerCenterError("领星站内广告汇总花费格式异常")
        # The unkeyed summary row covers the full query and repeats on each page.
        spend = format(amount, "f") if amount is not None else None
        return {"advertiserId": advertiser_id, "startDate": start_text, "endDate": end_text,
                "spend": spend, "summary": {"adSpend": spend}, "currency": summary.get("currency")}
