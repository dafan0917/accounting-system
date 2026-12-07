"""Walmart Seller Center offsite advertising billing history."""
from common.walmart import SellerCenter, SellerCenterError


PATH = "/aurora/v2/marketing-self-serve/gql"
OPERATION = "get_coop_billingHistory"
PAGE_SIZE = 100
QUERY = """
query get_coop_billingHistory($payload: InvoicePageableRequest!) {
  get_coop_billingHistory(pageableRequest: $payload) {
    pagination { pageNo pageSize totalCount totalPages }
    summary { totalDebitAmount totalCreditAmount totalAmount }
    invoices {
      additionalInfo invoiceId invoiceDate status amount currency paymentMode
      errorCode errorReason isSellerIssue billingDateFrom billingDateTo
      creditCardDetails { cardType status last4DigitCardNumber expiryDate }
      chargeType
    }
  }
}
"""


class WalmartOffsiteAdBilling(SellerCenter):
    def billing_history(self, start, end):
        if start > end:
            raise ValueError("站外广告账单结束日期不能早于起始日期")
        filters = {"limit": PAGE_SIZE, "startDate": start.isoformat(), "endDate": end.isoformat()}
        invoices = []
        page_number = 0
        while True:
            result = self._request(PATH, {"query": QUERY, "variables": {
                "payload": {**filters, "pageNumber": page_number},
            }})
            if result.get("errors"):
                raise SellerCenterError(f"沃尔玛 {OPERATION} 返回 GraphQL 错误")
            try:
                history = result["data"][OPERATION]
                page = history["pagination"]
                rows = history["invoices"]
                count = page["totalCount"]
                pages = page["totalPages"]
                returned_page = page["pageNo"]
            except (KeyError, TypeError) as exc:
                raise SellerCenterError("沃尔玛站外广告账单缺少分页或明细数据") from exc
            if (not isinstance(rows, list) or type(count) is not int or count < 0
                    or type(pages) is not int or pages < 0 or returned_page != page_number):
                raise SellerCenterError("沃尔玛站外广告账单分页数据异常")
            if page_number == 0:
                expected_count, expected_pages = count, pages
                summary = history.get("summary")
            if count != expected_count or pages != expected_pages or (not rows and count):
                raise SellerCenterError("沃尔玛站外广告账单分页期间数据发生变化，请重试")
            invoices.extend(rows)
            if page_number + 1 >= expected_pages:
                break
            page_number += 1
        if len(invoices) != expected_count:
            raise SellerCenterError("沃尔玛站外广告账单明细数量与接口总数不一致")
        return {"startDate": filters["startDate"], "endDate": filters["endDate"],
                "totalCount": expected_count, "summary": summary, "invoices": invoices}
