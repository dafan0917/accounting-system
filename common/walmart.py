"""Shared read-only request helpers for Walmart Seller Center."""
from common.http import get_json

_ORIGIN = "https://seller.walmart.com"


class SellerCenterError(RuntimeError):
    """The Seller Center returned an error or an incomplete response."""


class SellerCenter:
    def __init__(self, headers=None, *, transport=get_json):
        self.headers = dict(headers or {})
        self.transport = transport

    def _request(self, path, body=None):
        result = self.transport(f"{_ORIGIN}{path}", self.headers, body)
        if not isinstance(result, dict):
            raise SellerCenterError("沃尔玛响应格式异常")
        return result

    def _page(self, path, operation, query, params, field):
        result = self._request(path, {"query": query, "variables": {"params": params}})
        if result.get("errors"):
            raise SellerCenterError(f"沃尔玛 {operation} 返回 GraphQL 错误")
        try:
            info = result["data"][operation]["orderInfo"]
            rows, page = info[field], info["pageInfo"]
        except (KeyError, TypeError) as exc:
            raise SellerCenterError(f"沃尔玛 {operation} 缺少订单或分页数据") from exc
        if not isinstance(rows, list) or not isinstance(page, dict):
            raise SellerCenterError(f"沃尔玛 {operation} 返回了无效的分页数据")
        return rows, page
