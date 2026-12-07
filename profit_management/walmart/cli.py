"""Interactive login followed by a read-only Hongzhan profit query."""
from datetime import date
from getpass import getpass
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from common.config import load_env
from .hongzhan import HongzhanCaptchaError, HongzhanError, HongzhanProfit


def add_arguments(parser, *, env):
    parser.add_argument("--from", dest="start", type=date.fromisoformat, required=True, help="仓库发货起始日期")
    parser.add_argument("--to", dest="end", type=date.fromisoformat, help="仓库发货结束日期，默认同起始日期")
    parser.add_argument("--env", type=Path, default=env)


def run(args, parser):
    end = args.end or args.start
    if args.start > end:
        parser.error("结束日期须晚于或等于起始日期")
    try:
        load_env(args.env)
        client = HongzhanProfit(os.environ.get("HONGZHAN_TOKEN"),
                                token_header=os.environ.get("HONGZHAN_TOKEN_HEADER", "X-Access-Token"))
        if not os.environ.get("HONGZHAN_TOKEN"):
            phone = os.environ.get("HONGZHAN_PHONE") or input("鸿展手机号：").strip()
            password = os.environ.get("HONGZHAN_PASSWORD") or getpass("鸿展密码：")
            for attempt in range(2):
                check_key, image, suffix = client.captcha_challenge()
                with TemporaryDirectory(prefix="hongzhan-captcha-") as directory:
                    path = Path(directory) / f"captcha{suffix}"
                    path.write_bytes(image)
                    print(f"请打开验证码图片 {path}", flush=True)
                    captcha = input("请输入图片上的数字：").strip()
                try:
                    client.login(phone, password, captcha=captcha, check_key=check_key)
                    break
                except HongzhanCaptchaError:
                    if attempt:
                        raise
                    print("鸿展拒绝了本次验证码，正在获取新图", flush=True)
        count = sum(1 for _ in client.iter_order_profits(args.start, end))
        print(f"已读取 {args.start} 至 {end} 的鸿展沃尔玛订单利润，共 {count} 条")
    except (HongzhanError, OSError, ValueError, EOFError) as exc:
        print(f"鸿展订单利润查询失败：{exc}", file=sys.stderr)
        return 1
    return 0
