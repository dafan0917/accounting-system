"""YunExpress business charges using an authenticated customer session."""
from base64 import b64decode, b64encode
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from http.cookiejar import CookieJar
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

from common.config import load_env
from common.http import get_json, required
from .dianxiaomi import iter_walmart_orders, latest_export, text


PASSPORT = "https://passport.yunexpress.cn"
PORTAL = "https://oms2.yunexpress.cn"
FREIGHT_URL = "https://ucv2.yunexpress.cn/ars/api/OmsApi/FindFreightList"
BEIJING = timezone(timedelta(hours=8))
AUTH_COOKIE = "YUN_EXPRESS_AUTH"
WAYBILL_BATCH_SIZE = 50
FREIGHT_PAGE_SIZE = 200
STRONG_PASSWORD = re.compile(r"(?=.*[a-z])(?=.*[A-Z])(?=.*[0-9])[a-zA-Z0-9`~!@#$%^&*+-|\[{}\];<>-_]{8,16}")
# Public key published by the YunExpress login page, used with RSA PKCS#1 v1.5.
PUBLIC_KEY = (
    "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQCoMQ8qT0rfqz6U0mzpO5jctn+bE7O+"
    "LSaFxJiRmTRHSSZ4zeFkzuiTunPO8xfqkMNghJjnSXIwTjemWHGvYY+TZE5ljVFUoMUf+"
    "m4OvBp57IO1FTDVlanLgLD6CSnei3MYZQjsof01R9366k01q3ndON7gCRI/1XDw+h3/gQ5lbQIDAQAB"
)


class YunExpressError(RuntimeError):
    pass


def encrypt_password(password):
    try:
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.primitives.serialization import load_der_public_key
    except ImportError as exc:
        raise YunExpressError("请先安装 requirements-walmart.txt 中的云途登录依赖") from exc
    key = load_der_public_key(b64decode(PUBLIC_KEY))
    return b64encode(key.encrypt(password.encode("utf-8"), padding.PKCS1v15())).decode("ascii")


class YunExpress:
    def __init__(self):
        self.cookies = CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.cookies))
        self.logged_in = False

    def _login_request(self, username, encoded_password, password_strength, captcha):
        headers = {"Origin": PASSPORT, "Referer": PASSPORT + "/login/",
                   "Language": "ZH", "Accept-Language": "zh_CN"}
        # Match the browser's password-strength flag and login form fields.
        return get_json(PASSPORT + "/Login/LoginValidation", headers, {
            "userName": username, "password": encoded_password, "validateCode": captcha,
            "passwordStrength": password_strength, "returnUrl": PORTAL,
            "phone": None, "phoneCode": None, "phoneArea": 86,
            "moduleType": "Login", "user_id": "", "businessType": "",
        }, open_request=self.opener.open)

    def login(self, username, password, *, read_captcha=None):
        self.logged_in = False
        self.cookies.clear()
        encoded_password = encrypt_password(password)
        password_strength = int(STRONG_PASSWORD.fullmatch(password) is not None)
        result = self._login_request(username, encoded_password, password_strength, None)
        data = result.get("Data") if isinstance(result, dict) else None
        if (isinstance(data, dict) and result.get("IsSuccess") is not True
                and str(data.get("Times", "")).isdigit() and int(data["Times"]) >= 3):
            if read_captcha is None:
                raise YunExpressError("云途要求图片验证码，请在交互终端运行")
            params = urlencode({"width": 150, "height": 50, "type": "Login"})
            with self.opener.open(PASSPORT + "/send/imageValidateCode?" + params, timeout=20) as response:
                image = response.read()
            code = read_captcha(image).strip()
            if not code:
                raise YunExpressError("未输入云途验证码")
            result = self._login_request(username, encrypt_password(password), password_strength, code)
        if not isinstance(result, dict) or result.get("IsSuccess") is not True:
            raise YunExpressError("云途登录未成功，请检查账号、密码或验证码")
        # Confirm the actual session cookie applies to the freight host before querying.
        probe = Request(FREIGHT_URL)
        self.cookies.add_cookie_header(probe)
        if not any(part.strip().startswith(AUTH_COOKIE + "=") and part.partition("=")[2].strip()
                   for part in (probe.get_header("Cookie") or "").split(";")):
            raise YunExpressError("云途登录成功，但未取得业务扣费接口所需的会话 Cookie")
        self.logged_in = True

    def freight(self, start, end, *, waybills=(), page_size=FREIGHT_PAGE_SIZE):
        if not self.logged_in:
            raise YunExpressError("请先登录云途")
        if start > end or page_size < 1:
            raise ValueError("云途扣费查询须提供有效的日期区间和分页条数")
        begin = datetime.combine(start, time.min, BEIJING)
        finish = datetime.combine(end, time(23, 59, 59), BEIJING)
        params = {
            "Count": page_size, "SystemId": 1, "BodyId": 5, "WaybillNumbers": list(waybills),
            "BeginDate": begin.strftime("%Y-%m-%d %H:%M:%S"), "EndDate": finish.strftime("%Y-%m-%d %H:%M:%S"),
            "BeginDate_utc": begin.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "EndDate_utc": finish.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        rows = []
        total = None
        offset = 0
        headers = {"Origin": PORTAL, "Referer": PORTAL + "/", "Accept-Language": "zh_CN"}
        while total is None or offset < total:
            try:
                page = get_json(FREIGHT_URL, headers, {**params, "StartIndex": offset},
                                open_request=self.opener.open)
            except HTTPError as exc:
                if exc.code in (401, 403):
                    self.logged_in = False
                    raise YunExpressError(f"云途业务扣费请求鉴权失败（HTTP {exc.code}）") from exc
                raise
            if not isinstance(page, dict):
                raise YunExpressError("云途业务扣费响应格式有误")
            items, count = page.get("InnerList"), page.get("TotalCount")
            if type(count) is not int or count < 0 or not isinstance(items, list):
                raise YunExpressError("云途业务扣费响应缺少有效分页数据")
            if total is None:
                total = count
            if count != total or len(items) > page_size or len(rows) + len(items) > total:
                raise YunExpressError("云途业务扣费分页结果不完整，请重新查询")
            rows.extend(items)
            # Some intermediate pages contain fewer rows than the requested count.
            offset += page_size
        if len(rows) != total:
            raise YunExpressError(f"云途业务扣费分页返回 {len(rows)} 条，接口总数为 {total} 条，请重新查询")
        return {"startDate": start.isoformat(), "endDate": end.isoformat(),
                "TotalCount": total, "InnerList": rows}


def match_order_freight(client, orders, start, end):
    waybills = list(dict.fromkeys(row["物流单号"] for row in orders if row["物流单号"]))
    charges = defaultdict(list)
    for offset in range(0, len(waybills), WAYBILL_BATCH_SIZE):
        batch = waybills[offset:offset + WAYBILL_BATCH_SIZE]
        requested = set(batch)
        for row in client.freight(start, end, waybills=batch)["InnerList"]:
            waybill = text(row.get("WaybillNumber"))
            if waybill in requested:
                charges[waybill].append({field: row.get(field) for field in (
                    "WaybillNumber", "OtherAmount", "OtherCurrencyCode", "TransactionDate", "TransactionType", "FkCode",
                )})

    matched_orders = []
    for order in orders:
        waybill = order["物流单号"]
        lines = charges.get(waybill, [])
        line = lines[0] if len(lines) == 1 else {}
        if not waybill:
            status = "订单无物流单号"
        elif not lines:
            status = "云途未查到扣费"
        elif len(lines) > 1:
            status = "多条扣费待确认"
        elif line["OtherAmount"] in (None, ""):
            status = "云途未返回OtherAmount"
        else:
            status = "已匹配"
        matched_orders.append({**order, "WaybillNumber": waybill, "OtherAmount": line.get("OtherAmount"),
                               "OtherCurrencyCode": line.get("OtherCurrencyCode"), "匹配结果": status,
                               "云途扣费明细": lines})
    return {"startDate": start.isoformat(), "endDate": end.isoformat(), "waybillCount": len(waybills),
            "matchedWaybillCount": len(charges), "orders": matched_orders}


def read_captcha(image):
    if not sys.stdin.isatty():
        raise YunExpressError("云途要求图片验证码，请在交互终端运行")
    suffix = ".png" if image.startswith(b"\x89PNG\r\n\x1a\n") else ".jpg"
    if suffix == ".jpg" and not image.startswith(b"\xff\xd8\xff"):
        raise YunExpressError("云途未返回有效的图片验证码")
    with TemporaryDirectory(prefix="yunexpress-") as folder:
        path = Path(folder) / ("captcha" + suffix)
        path.write_bytes(image)
        print(f"请查看验证码图片 {path}")
        return input("云途验证码：")


def add_arguments(parser, *, env, reports, dianxiaomi_inputs):
    parser.add_argument("--from", dest="start", type=date.fromisoformat, required=True, help="开始日期 YYYY-MM-DD")
    parser.add_argument("--to", dest="end", type=date.fromisoformat, required=True, help="结束日期 YYYY-MM-DD")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--waybill", action="append", default=[], help="云途运单号，可重复指定")
    source.add_argument("--dianxiaomi", action="store_true", help="按最新店小秘订单的物流单号查询")
    source.add_argument("--order-file", type=Path, help="按指定店小秘订单 Excel 的物流单号查询")
    parser.add_argument("--env", type=Path, default=env)
    parser.add_argument("--output", type=Path, help="输出 JSON 路径")
    parser.set_defaults(yunexpress_reports=reports, dianxiaomi_inputs=dianxiaomi_inputs)


def run(args, parser):
    if args.start > args.end:
        parser.error("结束日期不能早于开始日期")
    try:
        load_env(args.env)
        order_file = args.order_file
        if args.dianxiaomi:
            order_file = latest_export(args.dianxiaomi_inputs, "order")
        client = YunExpress()
        if order_file is not None:
            orders = list(iter_walmart_orders(order_file))
            if any(order["物流单号"] for order in orders):
                client.login(required("YUNEXPRESS_USERNAME"), required("YUNEXPRESS_PASSWORD"), read_captcha=read_captcha)
            result = match_order_freight(client, orders, args.start, args.end)
            result["orderSource"] = order_file.name
            prefix = "店小秘运单扣费"
            summary = f"云途匹配 {result['matchedWaybillCount']} / {result['waybillCount']} 个运单号"
        else:
            client.login(required("YUNEXPRESS_USERNAME"), required("YUNEXPRESS_PASSWORD"), read_captcha=read_captcha)
            result = client.freight(args.start, args.end, waybills=args.waybill)
            prefix = "业务扣费"
            summary = f"云途业务扣费 {result['TotalCount']} 条"
        path = args.output or args.yunexpress_reports / f"{prefix}_{args.start}_{args.end}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, ValueError, RuntimeError, EOFError) as exc:
        print(f"云途取数失败：{exc}", file=sys.stderr)
        return 1
    print(f"{summary}，已保存到 {path.resolve()}")
    return 0
