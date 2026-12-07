"""Command-line entry point for the accounting system."""
import argparse
from pathlib import Path

from advertising import reconcile
from common import exchange_rates
import walmart_accounting
from order_management.walmart import cli as walmart
from order_management.walmart.orders import wfs_cost
from profit_management.walmart import cli as hongzhan
from profit_management.walmart import dianxiaomi, yunexpress


def main(argv=None):
    root = Path(__file__).resolve().parent
    env = root / ".env"
    parser = argparse.ArgumentParser(description="经营会计系统")
    modules = parser.add_subparsers(dest="module", required=True)
    advertising = modules.add_parser("advertising", help="广告监控数据查询与对账")
    reconcile.add_arguments(advertising, env=env, reports=root / "reports" / "advertising")
    advertising.set_defaults(handler=reconcile.run, module_parser=advertising)
    rates = modules.add_parser("exchange-rates", help="从正式会计系统查询我的汇率")
    exchange_rates.add_arguments(rates, env=env)
    rates.set_defaults(handler=exchange_rates.run, module_parser=rates)
    profits = modules.add_parser("hongzhan-profit", help="登录鸿展并查询沃尔玛订单利润")
    hongzhan.add_arguments(profits, env=env)
    profits.set_defaults(handler=hongzhan.run, module_parser=profits)
    walmart_data = modules.add_parser("walmart-data", help="打开紫鸟店铺并拉取沃尔玛数据")
    walmart.add_arguments(walmart_data, env=env, reports=root / "reports" / "walmart")
    walmart_data.set_defaults(handler=walmart.run, module_parser=walmart_data)
    walmart_account = modules.add_parser("walmart-accounting", help="查询会计系统中的沃尔玛订单和利润")
    walmart_accounting.add_arguments(walmart_account, env=env, reports=root / "reports" / "walmart" / "accounting")
    walmart_account.set_defaults(handler=walmart_accounting.run, module_parser=walmart_account)
    walmart_wfs_cost = modules.add_parser("walmart-wfs-cost", help="按日期查询领星 WFS 成本计价")
    wfs_cost.add_arguments(walmart_wfs_cost, env=env, reports=root / "reports" / "walmart" / "orders")
    walmart_wfs_cost.set_defaults(handler=wfs_cost.run, module_parser=walmart_wfs_cost)
    dmx = modules.add_parser("walmart-dianxiaomi", help="提取店小秘订单和采购成本供沃尔玛对账")
    dianxiaomi.add_arguments(dmx, inputs=root / "data" / "walmart" / "dianxiaomi",
                            reports=root / "reports" / "walmart" / "dianxiaomi")
    dmx.set_defaults(handler=dianxiaomi.run, module_parser=dmx)
    yun_freight = modules.add_parser("yunexpress-freight", help="登录云途并查询业务扣费明细")
    yunexpress.add_arguments(yun_freight, env=env, reports=root / "reports" / "walmart" / "yunexpress",
                            dianxiaomi_inputs=root / "data" / "walmart" / "dianxiaomi")
    yun_freight.set_defaults(handler=yunexpress.run, module_parser=yun_freight)
    args = parser.parse_args(argv)
    return args.handler(args, args.module_parser)


if __name__ == "__main__":
    raise SystemExit(main())
