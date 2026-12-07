"""Hongzhan order profit queries for Walmart self-fulfilled orders."""
import base64
from binascii import Error as Base64Error
from datetime import date
from functools import partial
from http.cookiejar import CookieJar
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, build_opener

from common.http import get_json

_ORIGIN = "https://api.hzcwin.com"
DEFAULT_PAGE_SIZE = 100
_FIELDS = (
    "id,,id,platformUserName,platform,dateWarehouseShipping,saleOrderCode,refNo,"
    "shippingMethodNo,countryCode,skuQuantity,productCount,orderWeight,shippingMethod,"
    "currency,currentRate,orderTotalAmountOrg,platformCostOrg,otherFeeOrg,orderTotalAmount,"
    "platformCost,otherFee,purchaseCost,purchaseShippingFee,shippingFee,warehouseFee,"
    "compensationFee,totalCost,grossProfit,grossProfitRate,userAccount,warehouseId,systemNote,action"
)


class HongzhanError(RuntimeError):
    """Hongzhan authentication or data retrieval failed."""


class HongzhanCaptchaError(HongzhanError):
    """Hongzhan rejected a login captcha."""


class HongzhanProfit:
    def __init__(self, token=None, *, token_header="X-Access-Token", transport=None):
        self._token = token
        self._token_header = token_header
        if transport is None:
            opener = build_opener(HTTPCookieProcessor(CookieJar()))
            transport = partial(get_json, open_request=opener.open)
        self._transport = transport

    def _request(self, path, *, headers=None, body=None, expected_code="200"):
        try:
            payload = self._transport(_ORIGIN + path, headers, body)
        except HTTPError as exc:
            if exc.code in (401, 403):
                raise HongzhanError(f"鸿展接口拒绝请求（HTTP {exc.code}），请检查登录或访问权限") from exc
            raise
        if not isinstance(payload, dict):
            raise HongzhanError("鸿展响应格式异常")
        if payload.get("success") is not True or str(payload.get("code")) != expected_code:
            code = payload.get("code")
            status = str(code) if str(code).isdigit() else "未知"
            if path == "/sys/login" and status == "412":
                raise HongzhanCaptchaError("鸿展拒绝了本次验证码（412）")
            raise HongzhanError(f"鸿展请求未成功（业务状态码 {status}）")
        result = payload.get("result")
        if result is None:
            raise HongzhanError("鸿展响应缺少结果")
        return result

    def captcha_challenge(self):
        """Return a fresh challenge key and the image to show the user."""
        server_time = self._request("/sys/common/getServerTimestamp")
        if type(server_time) is not int or server_time < 10**12:
            raise HongzhanError("鸿展返回的服务器毫秒时间戳无效")
        # The login page generates a fresh key from the browser clock after the server-time request.
        check_key = time.time_ns() // 1_000_000
        encoded = self._request(f"/sys/captcha/login/{check_key}?_t={check_key // 1000}",
                                expected_code="0")
        if not isinstance(encoded, str):
            raise HongzhanError("鸿展响应缺少验证码图片")
        media, _, data = encoded.partition(",")
        formats = {"data:image/jpeg;base64": (".jpg", b"\xff\xd8\xff"),
                   "data:image/jpg;base64": (".jpg", b"\xff\xd8\xff"),
                   "data:image/png;base64": (".png", b"\x89PNG\r\n\x1a\n")}
        if media not in formats:
            raise HongzhanError("鸿展验证码图片格式无效")
        suffix, signature = formats[media]
        try:
            image = base64.b64decode(data, validate=True)
        except Base64Error as exc:
            raise HongzhanError("鸿展验证码图片无法解码") from exc
        if not image.startswith(signature):
            raise HongzhanError("鸿展验证码图片内容格式无效")
        return check_key, image, suffix

    def login(self, phone, password, *, captcha, check_key, area_code="86", remember_me=True):
        """Use the manually entered code and matching challenge key once."""
        if (not isinstance(captcha, str) or not captcha.isascii() or not captcha.isdigit()
                or type(check_key) is not int or check_key <= 0):
            raise ValueError("请输入同一次验证码挑战的数字验证码和有效 checkKey")
        self._token = None
        result = self._request("/sys/login", body={
            "phone": phone, "password": password, "captcha": captcha,
            "areaCode": area_code, "checkKey": check_key, "remember_me": remember_me,
        })
        token = result.get("token") if isinstance(result, dict) else None
        if not isinstance(token, str) or not token.strip():
            raise HongzhanError("鸿展登录响应未返回 token")
        self._token = token

    def order_profit_page(self, start, end, *, page_no=1, page_size=DEFAULT_PAGE_SIZE, sale_order_code="waL"):
        if not isinstance(start, date) or not isinstance(end, date) or start > end:
            raise ValueError("请输入有效的仓库发货日期范围")
        if type(page_no) is not int or type(page_size) is not int or min(page_no, page_size) < 1:
            raise ValueError("页码和每页条数须为正整数")
        if not self._token:
            raise HongzhanError("请先登录鸿展或提供有效 token")
        params = urlencode({
            "_t": int(time.time()),
            "dateWarehouseShipping_begin": f"{start:%Y-%m-%d} 00:00:00",
            "dateWarehouseShipping_end": f"{end:%Y-%m-%d} 23:59:59",
            "saleOrderCode": sale_order_code, "column": "createTime", "order": "desc",
            "field": _FIELDS, "pageNo": page_no, "pageSize": page_size,
        })
        result = self._request(f"/bms/logisticsOrderProfit/list?{params}",
                               headers={self._token_header: self._token})
        records = result.get("records") if isinstance(result, dict) else None
        if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
            raise HongzhanError("鸿展订单利润响应缺少有效的明细")
        if (result.get("current") != page_no or type(result.get("pages")) is not int
                or type(result.get("total")) is not int or min(result["pages"], result["total"]) < 0):
            raise HongzhanError("鸿展订单利润分页信息异常")
        return result

    def iter_order_profits(self, start, end, *, page_size=DEFAULT_PAGE_SIZE, sale_order_code="waL"):
        page_no, received = 1, 0
        while True:
            page = self.order_profit_page(start, end, page_no=page_no,
                                          page_size=page_size, sale_order_code=sale_order_code)
            records = page["records"]
            received += len(records)
            done = page_no >= page["pages"]
            if (received > page["total"] or (done and received != page["total"])
                    or (not done and not records)):
                raise HongzhanError("鸿展订单利润分页返回的明细数不完整")
            yield from records
            if done:
                return
            page_no += 1
