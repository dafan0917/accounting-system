"""Accounting system Walmart order list."""


def orders(client, start, end):
    return client.collect_pages("/erp/walmart-order/page", [
        ("startTime", f"{start} 00:00:00"), ("endTime", f"{end} 23:59:59"),
        ("amountCurrency", "ORIGINAL"),
    ], page_size=100)
