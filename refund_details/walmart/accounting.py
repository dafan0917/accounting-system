"""Accounting system Walmart refund details."""


def refunds(client, start, end):
    return client.collect_pages("/erp/walmart-profit/refund/page", [
        ("startDate", start.isoformat()), ("endDate", end.isoformat()),
    ], page_size=20)
