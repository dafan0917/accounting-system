"""Walmart order list, with cursor pagination."""
from common.walmart import SellerCenter, SellerCenterError

_ORDERS = "get_orders_getAllOrders"
_DEFAULT_PAGE_SIZE = 200

_ORDERS_QUERY = """
query get_orders_getAllOrders($params: SearchParams) {
  get_orders_getAllOrders(searchParams: $params) {
    orderInfo {
      pageInfo { pageCount nextCursor totalCount }
      purchaseOrders {
        purchaseOrderId customerOrderId referenceOrderNo orderDate totalLines
        shippingInfo { shipFromCountry postalAddress { country } }
        shipNode { type }
        orderSummary {
          totalAmount { amount currency }
          orderSubTotals { fundingType subTotalType totalAmount { amount currency } }
        }
        poLines {
          lineId primeLineNo sequenceId poLineStatus poLineStatusDescription orderType quantity
          fulfillmentType { fulfillmentOption shipMethod shippingProgramType }
          productDetails { sku itemId productName imageURL productUrl }
          chargesPerItem { chargeType chargeName chargeAmount { amount currency } }
        }
      }
    }
  }
}
"""


def reconciliation_order(order):
    summary = order.get("orderSummary") or {}
    total = summary.get("totalAmount") or {}
    subtotals = {
        item.get("subTotalType"): (item.get("totalAmount") or {}).get("amount")
        for item in summary.get("orderSubTotals") or ()
    }
    items = []
    for line in order.get("poLines") or ():
        product = line.get("productDetails") or {}
        items.append({
            "sequenceId": line.get("sequenceId"),
            "sku": product.get("sku"),
            "productName": product.get("productName"),
            "quantity": line.get("quantity"),
            "poLineStatus": line.get("poLineStatus"),
        })
    return {
        "purchaseOrderId": order.get("purchaseOrderId"),
        "orderType": (order.get("shipNode") or {}).get("type"),
        "country": ((order.get("shippingInfo") or {}).get("postalAddress") or {}).get("country"),
        "orderDate": order.get("orderDate"),
        "productAmount": subtotals.get("PRODUCT"),
        "shippingAmount": subtotals.get("SHIPPING"),
        "taxAmount": subtotals.get("TAX"),
        "amount": total.get("amount"),
        "currency": total.get("currency"),
        "items": items,
    }


class WalmartOrders(SellerCenter):
    def order_page(self, *, order_group="All", limit=_DEFAULT_PAGE_SIZE, cursor="*"):
        return self._page(
            "/aurora/v2/auroraOrderService/gql", _ORDERS, _ORDERS_QUERY,
            {"orderGroups": order_group, "pageInfo": {"limit": str(limit), "cursor": cursor}},
            "purchaseOrders",
        )

    def iter_orders(self, *, order_group="All", limit=_DEFAULT_PAGE_SIZE):
        cursor = "*"
        seen = {cursor}
        received = 0
        while True:
            rows, page = self.order_page(order_group=order_group, limit=limit, cursor=cursor)
            received += len(rows)
            total = page.get("totalCount")
            if type(total) is int and received > total:
                raise SellerCenterError("沃尔玛订单分页条数超过接口总数")
            yield from rows
            # Seller Center can still return a cursor on the last page.
            if type(total) is int and received == total:
                return
            cursor = page.get("nextCursor")
            if not cursor:
                if type(total) is int and received < total:
                    raise SellerCenterError("沃尔玛订单分页提前结束")
                return
            if not isinstance(cursor, str) or cursor in seen or not rows:
                raise SellerCenterError("沃尔玛订单分页游标异常")
            seen.add(cursor)
