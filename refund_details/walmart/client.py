"""Walmart returns, with offset pagination."""
from common.walmart import SellerCenter, SellerCenterError

_RETURNS = "get_return_orderDetails"
_DEFAULT_PAGE_SIZE = 100

_RETURNS_QUERY = """
query get_return_orderDetails($params: SearchParams) {
  get_return_orderDetails(searchParams: $params) {
    orderInfo {
      pageInfo { pageCount totalCount }
      returnOrders {
        returnOrderId customerOrderId returnOrderDate returnByDate refundMode orderType
        orderAmount { currencyAmount currencyUnit }
        returnOrderLines {
          lineId purchaseOrderId purchaseOrderLineNo refundStatus refundChannel
          refundDate returnInitiatedDate currentStatus returnType
          totalQuantity { unitOfMeasure measurementValue }
          item { id productName offerId }
          charges {
            category name
            amount { currencyAmount currencyUnit totalCurrencyAmount }
            tax { name amount { currencyAmount currencyUnit totalCurrencyAmount } }
          }
          chargeTotals {
            name fundingType amount { currencyAmount currencyUnit totalCurrencyAmount }
          }
        }
      }
    }
  }
}
"""


class WalmartRefunds(SellerCenter):
    def return_page(self, from_ms, to_ms, *, offset=0, limit=_DEFAULT_PAGE_SIZE, return_group=None):
        if type(from_ms) is not int or type(to_ms) is not int or not 0 <= from_ms <= to_ms:
            raise ValueError("退货时间范围须为有效的毫秒时间戳")
        return self._page(
            "/aurora/v2/return/gql", _RETURNS, _RETURNS_QUERY,
            {"returnByDateRange": {"fromDate": from_ms, "toDate": to_ms},
             "pageInfo": {"offset": offset, "limit": limit},
             "isInfoRequiredAtLineLevel": False, "returnGroup": return_group, "isReturnOrderEnabled": True},
            "returnOrders",
        )

    def iter_returns(self, from_ms, to_ms, *, limit=_DEFAULT_PAGE_SIZE, return_group=None):
        offset = 0
        while True:
            rows, page = self.return_page(from_ms, to_ms, offset=offset, limit=limit, return_group=return_group)
            total = page.get("totalCount")
            if type(total) is not int or total < 0 or offset + len(rows) > total:
                raise SellerCenterError("沃尔玛退货分页条数异常")
            yield from rows
            offset += len(rows)
            if offset == total:
                return
            if not rows:
                raise SellerCenterError("沃尔玛退货分页提前结束")
