"""Command-line entry point for the accounting system."""
import argparse
from pathlib import Path

from . import exchange_rates
from .advertising import reconcile


def main(argv=None):
    root = Path(__file__).resolve().parents[1]
    env = root / ".env"
    legacy_env = root.with_name("lingxing-ad-reconciliation") / ".env"
    if not env.exists() and legacy_env.is_file():
        env = legacy_env

    parser = argparse.ArgumentParser(description="经营会计系统")
    modules = parser.add_subparsers(dest="module", required=True)
    rates_directory = root / "config" / "exchange-rates"
    advertising = modules.add_parser("advertising", help="广告监控数据查询与对账")
    reconcile.add_arguments(advertising, env=env, rates=root / "config" / "advertising" / "rates.example.json",
                            synced_rates=rates_directory, reports=root / "reports" / "advertising")
    advertising.set_defaults(handler=reconcile.run, module_parser=advertising)
    rates = modules.add_parser("exchange-rates", help="从正式会计系统同步我的汇率")
    exchange_rates.add_arguments(rates, env=env, directory=rates_directory)
    rates.set_defaults(handler=exchange_rates.run, module_parser=rates)
    args = parser.parse_args(argv)
    return args.handler(args, args.module_parser)


if __name__ == "__main__":
    raise SystemExit(main())
