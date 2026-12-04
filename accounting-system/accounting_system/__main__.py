"""Command-line entry point for the accounting system."""
import argparse
from pathlib import Path

from .advertising.reconcile import add_arguments, run


def main(argv=None):
    root = Path(__file__).resolve().parents[1]
    env = root / ".env"
    legacy_env = root.with_name("lingxing-ad-reconciliation") / ".env"
    if not env.exists() and legacy_env.is_file():
        env = legacy_env

    parser = argparse.ArgumentParser(description="经营会计系统")
    modules = parser.add_subparsers(dest="module", required=True)
    advertising = modules.add_parser("advertising", help="广告监控数据查询与对账")
    add_arguments(advertising, env=env, rates=root / "config" / "advertising" / "rates.example.json",
                  reports=root / "reports" / "advertising")
    advertising.set_defaults(handler=run, module_parser=advertising)
    args = parser.parse_args(argv)
    return args.handler(args, args.module_parser)


if __name__ == "__main__":
    raise SystemExit(main())
