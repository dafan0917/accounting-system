"""Accounting system Walmart monthly settlement by principal."""


def settlements(client, month):
    params = [("settlementMonth", month)]
    return {
        "sellerSettlement": client.collect_pages("/erp/walmart-settlement/seller/principal/page", params,
                                                  page_size=20),
        "wfsSettlement": client.collect_pages("/erp/walmart-settlement/wfs/principal/page", params, page_size=20),
    }
