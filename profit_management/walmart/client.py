"""Walmart payment transactions by purchase order number."""
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from common.walmart import SellerCenter, SellerCenterError


def reconciliation_transactions(rows, purchase_order_id):
    fee_fields = {"service fee": "lastMileFee", "adjustment": "adjustmentFee", "wfs fee": "wfsFee"}
    totals = dict.fromkeys(("productCommission", "shippingCommission", *fee_fields.values()))
    for item in rows:
        if item.get("purchaseOrderNo") and str(item["purchaseOrderNo"]) != purchase_order_id:
            raise SellerCenterError("沃尔玛账单返回了其他采购单号")
        for line in item.get("transactionLines") or ():
            price = ((line.get("details") or {}).get("priceDetails") or {})
            commission = (price.get("commission") or {}).get("value") or {}
            amounts = {field: commission.get(field) for field in ("productCommission", "shippingCommission")}
            fee = fee_fields.get(str(line.get("transactionType") or "").strip().casefold())
            if fee:
                amounts[fee] = line.get("netPayable")
            for field, value in amounts.items():
                if value is None or value == "":
                    continue
                try:
                    amount = Decimal(str(value))
                except InvalidOperation as exc:
                    raise SellerCenterError(f"沃尔玛账单字段 {field} 金额无效") from exc
                if not amount.is_finite():
                    raise SellerCenterError(f"沃尔玛账单字段 {field} 金额无效")
                totals[field] = (totals[field] or Decimal(0)) + amount
    return {"purchaseOrderId": purchase_order_id,
            **{field: format(total, "f") if total is not None else None for field, total in totals.items()}}


class WalmartTransactions(SellerCenter):
    def transactions(self, purchase_order_id):
        if not isinstance(purchase_order_id, str) or not purchase_order_id.strip():
            raise ValueError("请输入沃尔玛采购单号")
        query = urlencode({"poNo": purchase_order_id.strip()})
        result = self._request(f"/aurora/v1/auroraPaymentsSettlementService/payment/search/transactions?{query}")
        payload = result.get("payload")
        rows = payload.get("response") if isinstance(payload, dict) else None
        if result.get("status") != "OK" or not isinstance(rows, list):
            raise SellerCenterError("沃尔玛账单交易请求失败或数据格式异常")
        return rows
