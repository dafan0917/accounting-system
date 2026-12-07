"""Accounting system Walmart advertising statistics."""


def ad_statistics(client, start, end):
    return client.collect_pages("/erp/walmart-profit/ad/page", [
        ("startDate", start.isoformat()), ("endDate", end.isoformat()), ("amountCurrency", "CNY"),
    ], page_size=20)
