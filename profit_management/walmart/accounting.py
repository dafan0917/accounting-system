"""Accounting system Walmart seller, WFS and principal profit reports."""


SELLER_ORDER_PROFIT_FIELDS = {
    "沃尔玛单号": "purchaseOrderId",
    "发货日期": "statTime",
    "平台单号": "platformOrderId",
    "负责人": "principalName",
    "采购成本": "purchaseCost",
    "采购运费": "purchaseShippingFee",
    "物流成本": "logisticsCost",
    "物流单号": "trackingNumber",
    "平台账号": "platformAccount",
    "国家": "countryCode",
    "订单总金额（人民币）": "orderAmountRmb",
    "订单总金额（原币）": "orderAmountOriginal",
    "佣金（人民币）": "commissionRmb",
    "佣金（原币）": "commissionOriginal",
    "原币币种": "currency",
    "订单毛利": "grossProfit",
    "订单毛利率": "grossProfitRate",
}


WFS_ORDER_PROFIT_FIELDS = {
    "订单日期": "orderTime",
    "沃尔玛单号": "purchaseOrderId",
    "店铺": "shopName",
    "负责人": "principalName",
    "团队": "teamName",
    "商品数量": "quantity",
    "订单总金额（人民币）": "orderAmountRmb",
    "订单总金额（原币）": "orderAmountOriginal",
    "佣金（人民币）": "commissionRmb",
    "佣金（原币）": "commissionOriginal",
    "原币币种": "currency",
    "采购成本": "purchaseCost",
    "头程费用": "firstMileCost",
    "尾程费用（人民币）": "serviceFeeRmb",
    "尾程费用（原币）": "serviceFeeOriginal",
    "调整费用（人民币）": "adjustmentFeeRmb",
    "调整费用（原币）": "adjustmentFeeOriginal",
    "WFS费（人民币）": "wfsFeeRmb",
    "WFS费（原币）": "wfsFeeOriginal",
    "参考汇率": "exchangeRate",
    "订单毛利": "grossProfit",
    "订单毛利率": "grossProfitRate",
}


def order_profit(client, path, params, fields):
    data = client.collect_pages(path, params, page_size=20)
    data["reconciliation"] = [
        {label: row.get(field) for label, field in fields.items()}
        for row in data["list"]
    ]
    return data


def profits(client, start, end):
    period = [("startDate", start.isoformat()), ("endDate", end.isoformat())]
    amounts = [*period, ("amountCurrency", "CNY")]
    return {
        "sellerProfit": order_profit(client, "/erp/walmart-profit/seller/order/page", amounts,
                                    SELLER_ORDER_PROFIT_FIELDS),
        "wfsProfit": order_profit(client, "/erp/walmart-profit/wfs/order/page", amounts,
                                 WFS_ORDER_PROFIT_FIELDS),
        "totalProfit": client.collect_pages("/erp/walmart-profit/total/principal/page",
                                            [*period, ("summaryType", "TOTAL")], page_size=20),
    }
