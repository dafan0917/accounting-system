"""Open a Ziniao shop and retrieve Walmart order, return and transaction data."""
from datetime import date, datetime, time, timedelta, timezone
from getpass import getpass
from ipaddress import ip_address
import json
import os
from pathlib import Path
import sys

from common.config import load_env
from common.http import required
from common.walmart import SellerCenterError
from common.walmart_session import ORDER_PATH, PAYMENTS_PATH, RETURN_PATH, WalmartBrowserSession
from common.ziniao import WorkflowError, ZIniao, attach
from profit_management.advertising import WalmartOffsiteAdBilling, WalmartOnsiteAdSpend
from profit_management.walmart import WalmartTransactions
from profit_management.walmart.client import reconciliation_transactions
from refund_details.walmart import WalmartRefunds
from .orders import WalmartOrders
from .orders.client import reconciliation_order


def add_arguments(parser, *, env, reports):
    parser.add_argument("--shop", required=True, help="紫鸟店铺名称或其中一段，例如店名中的负责人姓名")
    parser.add_argument("--purchase-order-id", help="指定账单交易的采购单号，默认抽查一个可用单号")
    parser.add_argument("--returns-from", type=date.fromisoformat, help="退货起始日（UTC）")
    parser.add_argument("--returns-to", type=date.fromisoformat, help="退货结束日（UTC）")
    parser.add_argument("--offsite-ads-from", type=date.fromisoformat, help="站外广告账单起始日")
    parser.add_argument("--offsite-ads-to", type=date.fromisoformat, help="站外广告账单结束日")
    parser.add_argument("--advertiser-id", type=int, help="沃尔玛站内广告的广告主 ID")
    parser.add_argument("--onsite-ads-from", type=date.fromisoformat, help="站内广告花费起始日")
    parser.add_argument("--onsite-ads-to", type=date.fromisoformat, help="站内广告花费结束日")
    parser.add_argument("--env", type=Path, default=env)
    parser.add_argument("--output", type=Path, help="JSON 文件路径")
    parser.set_defaults(walmart_reports=reports)


def return_range(args, defaults):
    if not args.returns_from:
        return defaults["fromDate"], defaults["toDate"]
    start = datetime.combine(args.returns_from, time.min, timezone.utc)
    end = datetime.combine(args.returns_to + timedelta(days=1), time.min, timezone.utc)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000) - 1


def sample_purchase_order(orders, returns):
    for order in orders:
        if order.get("purchaseOrderId") and any(
            str(line.get("poLineStatus", "")).lower() in {"shipped", "delivered"}
            for line in order.get("poLines") or ()
        ):
            return str(order["purchaseOrderId"])
    for refund in returns:
        for line in refund.get("returnOrderLines") or ():
            if line.get("purchaseOrderId"):
                return str(line["purchaseOrderId"])
    return None


def walmart_shop_has_device(shop):
    platform = (shop.get("platform_name") or "").strip().casefold()
    platform = platform.replace("－", "-").split("-", 1)[0].strip()
    if platform not in {"walmart", "沃尔玛"}:
        return False
    # getBrowserList exposes the assigned shop IP as its device signal.
    try:
        address = ip_address((shop.get("browserIp") or "").strip())
    except ValueError:
        return False
    return not address.is_unspecified


def find_walmart_shop(shops, keyword):
    keyword = keyword.strip().casefold()
    candidates = [
        shop for shop in shops
        if walmart_shop_has_device(shop)
        and keyword in (shop.get("browserName") or "").strip().casefold()
    ]
    exact = [shop for shop in candidates if shop["browserName"].strip().casefold() == keyword]
    matches = exact or candidates
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise WorkflowError("在有设备 IP 的沃尔玛店铺中找不到匹配的店名。")
    names = "\n".join(f"  - {shop['browserName'].strip()}" for shop in matches)
    raise WorkflowError(f"匹配到 {len(matches)} 家沃尔玛店铺，请用更具体的店名重试。\n{names}")


def run(args, parser):
    if not args.shop.strip():
        parser.error("--shop 须提供店铺名称或店名关键词")
    if bool(args.returns_from) != bool(args.returns_to):
        parser.error("--returns-from 和 --returns-to 须同时提供")
    if args.returns_from and args.returns_from > args.returns_to:
        parser.error("退货结束日期不能早于起始日期")
    if bool(args.offsite_ads_from) != bool(args.offsite_ads_to):
        parser.error("--offsite-ads-from 和 --offsite-ads-to 须同时提供")
    if args.offsite_ads_from and args.offsite_ads_from > args.offsite_ads_to:
        parser.error("站外广告账单结束日期不能早于起始日期")
    onsite_options = (args.advertiser_id, args.onsite_ads_from, args.onsite_ads_to)
    if any(value is not None for value in onsite_options):
        if any(value is None for value in onsite_options):
            parser.error("--advertiser-id、--onsite-ads-from 和 --onsite-ads-to 须同时提供")
        if args.advertiser_id <= 0 or args.onsite_ads_from > args.onsite_ads_to:
            parser.error("站内广告须提供有效的广告主 ID 和日期区间")
    service = None
    reconciliation = {}
    result = {"errors": {}, "reconciliation": reconciliation}
    try:
        load_env(args.env)
        config = {
            "company": required("ZINIAO_COMPANY"), "username": required("ZINIAO_USERNAME"),
            "client_path": required("ZINIAO_CLIENT_PATH"),
            "port": int(os.environ.get("ZINIAO_PORT") or "16851"),
            "driver_path": os.environ.get("ZINIAO_DRIVER_PATH"),
            "startup_timeout": 45, "api_timeout": 120, "core_timeout": 300,
        }
        client = ZIniao(config, os.environ.get("ZINIAO_PASSWORD") or getpass("紫鸟密码："))
        print(f"紫鸟 WebDriver 已就绪（{client.start()}）", flush=True)
        shop = find_walmart_shop(client.list_shops(), args.shop)
        store_name = shop["browserName"].strip()
        result["store"] = store_name
        info = client.open_shop(store_name, [shop])
        print(f"已打开店铺 {store_name}", flush=True)
        driver, service = attach(config, info, network=True)
        session = WalmartBrowserSession(driver)

        app_headers = {}
        try:
            headers, _ = session.page_context("/orders/manage-orders", ORDER_PATH, "get_orders_getAllOrders")
            app_headers.update(headers)
            result["orders"] = list(WalmartOrders(headers, transport=session.request).iter_orders())
            reconciliation["orders"] = [reconciliation_order(order) for order in result["orders"]]
            print(f"订单 {len(result['orders'])} 条", flush=True)
        except (SellerCenterError, OSError, ValueError) as exc:
            result["errors"]["orders"] = str(exc)

        try:
            headers, params = session.page_context(
                "/orders/returns?returnGroup=ALL", RETURN_PATH, "get_return_orderDetails"
            )
            app_headers.update(headers)
            start, end = return_range(args, params.get("returnByDateRange") or {})
            result["return_range_ms"] = {"from": start, "to": end}
            result["returns"] = list(WalmartRefunds(headers, transport=session.request).iter_returns(
                start, end, return_group=params.get("returnGroup")
            ))
            print(f"退货 {len(result['returns'])} 条", flush=True)
        except (SellerCenterError, OSError, ValueError, KeyError) as exc:
            result["errors"]["returns"] = str(exc)

        try:
            purchase_order_id = args.purchase_order_id or sample_purchase_order(
                result.get("orders", []), result.get("returns", [])
            )
            if not purchase_order_id:
                raise SellerCenterError("没有可用的采购单号，可用 --purchase-order-id 指定")
            session.navigate(PAYMENTS_PATH)
            result["transaction_purchase_order_id"] = purchase_order_id
            result["transactions"] = WalmartTransactions(app_headers, transport=session.request).transactions(
                purchase_order_id
            )
            reconciliation["transactions"] = reconciliation_transactions(result["transactions"], purchase_order_id)
            print(f"账单交易 {len(result['transactions'])} 条（抽查一个采购单号）", flush=True)
        except (SellerCenterError, OSError, ValueError) as exc:
            result["errors"]["transactions"] = str(exc)

        if args.offsite_ads_from:
            try:
                billing = WalmartOffsiteAdBilling(app_headers, transport=session.request).billing_history(
                    args.offsite_ads_from, args.offsite_ads_to
                )
                result["offsite_ad_billing"] = billing
                reconciliation["offsiteAds"] = {
                    "startDate": billing["startDate"],
                    "endDate": billing["endDate"],
                    "totalAmount": (billing.get("summary") or {}).get("totalAmount"),
                }
                print(f"站外广告账单 {billing['totalCount']} 条", flush=True)
            except (SellerCenterError, OSError, ValueError) as exc:
                result["errors"]["offsite_ad_billing"] = str(exc)

        if args.advertiser_id is not None:
            try:
                onsite = WalmartOnsiteAdSpend().spend(
                    args.advertiser_id, args.onsite_ads_from, args.onsite_ads_to
                )
                result["onsite_ad_spend"] = onsite
                reconciliation["onsiteAds"] = {
                    **{field: onsite[field] for field in ("advertiserId", "startDate", "endDate", "currency")},
                    "adSpend": onsite["summary"]["adSpend"],
                }
                print(f"站内广告花费 {onsite['spend']}", flush=True)
            except (SellerCenterError, OSError, ValueError) as exc:
                result["errors"]["onsite_ad_spend"] = str(exc)

        stamp = datetime.now(timezone(timedelta(hours=8))).strftime("%Y%m%d-%H%M%S")
        output = args.output or args.walmart_reports / f"{stamp}.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"数据文件 {output.resolve()}", flush=True)
    except (WorkflowError, SellerCenterError, OSError, ValueError) as exc:
        print(f"沃尔玛取数失败：{exc}", file=sys.stderr)
        return 1
    finally:
        if service:
            service.stop()
    for module, error in result["errors"].items():
        print(f"{module}：{error}", file=sys.stderr)
    return 2 if result["errors"] else 0
