"""Use the current Walmart session in the selected Ziniao browser."""
import base64
import json
import time
from urllib.parse import urlsplit

from .walmart import SellerCenterError, _ORIGIN

ORDER_PATH = "/aurora/v2/auroraOrderService/gql"
RETURN_PATH = "/aurora/v2/return/gql"
PAYMENTS_PATH = "/payments/statements"
ADVERTISING_ORIGIN = "https://advertising.walmart.com"
_ALLOWED_ORIGINS = (_ORIGIN, ADVERTISING_ORIGIN)

_FETCH = """
const [url, body, headers, done] = arguments;
const options = {credentials: 'same-origin', redirect: 'error', headers: {...headers}};
if (body !== null) {
    options.method = 'POST';
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
}
fetch(url, options).then(async response => {
    if (!response.ok) return done({status: response.status});
    try { done({status: response.status, data: await response.json()}); }
    catch { done({status: response.status, invalid: true}); }
}).catch(() => done({status: 0}));
"""


class WalmartBrowserSession:
    def __init__(self, driver):
        self.driver = driver
        self.driver.set_script_timeout(25)
        self.driver.execute_cdp_cmd("Network.enable", {})

    def navigate(self, page, *, origin=_ORIGIN):
        if origin not in _ALLOWED_ORIGINS:
            raise SellerCenterError("不支持该沃尔玛页面来源")
        self.driver.get(origin + page)
        current = urlsplit(self.driver.current_url)
        if f"{current.scheme}://{current.netloc}" != origin or "login" in current.path.lower():
            service = "Walmart Connect" if origin == ADVERTISING_ORIGIN else "沃尔玛 Seller Center"
            raise SellerCenterError(f"请在该紫鸟店铺窗口完成 {service} 登录")

    def page_context(self, page, api_path, operation, timeout=20):
        """Read the application's own request context after navigating its page."""
        from selenium.common.exceptions import WebDriverException

        self.driver.get_log("performance")
        self.navigate(page)
        requests, responses = {}, set()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for entry in self.driver.get_log("performance"):
                message = json.loads(entry["message"])["message"]
                params = message.get("params", {})
                request_id = params.get("requestId")
                kind = message.get("method")
                item = params.get("request" if kind == "Network.requestWillBeSent" else "response", {})
                url = urlsplit(item.get("url", ""))
                if url.hostname != "seller.walmart.com" or url.path != api_path:
                    continue
                if kind == "Network.requestWillBeSent":
                    requests[request_id] = item
                elif kind == "Network.responseReceived" and item.get("status") == 200:
                    responses.add(request_id)
            for request_id in responses.intersection(requests):
                try:
                    raw = self.driver.execute_cdp_cmd("Network.getResponseBody", {"requestId": request_id})
                    content = base64.b64decode(raw["body"]) if raw["base64Encoded"] else raw["body"]
                    if operation not in (json.loads(content).get("data") or {}):
                        continue
                    request = requests[request_id]
                    post = request.get("postData") or self.driver.execute_cdp_cmd(
                        "Network.getRequestPostData", {"requestId": request_id}
                    )["postData"]
                    params = json.loads(post).get("variables", {}).get("params") or {}
                except (ValueError, KeyError, WebDriverException):
                    continue
                headers = {name.lower(): value for name, value in request.get("headers", {}).items()
                           if name.lower().startswith(("wm_", "wm-", "x-walmart-", "x-csrf-", "x-xsrf-"))
                           or name.lower() in ("authorization", "tenant-id")}
                return headers, params
            time.sleep(0.4)
        raise SellerCenterError(f"沃尔玛页面未返回可用的 {operation} 请求")

    def request(self, url, headers, body):
        if not any(url.startswith(origin + "/") and self.driver.current_url.startswith(origin + "/")
                   for origin in _ALLOWED_ORIGINS):
            raise SellerCenterError("沃尔玛请求与当前店铺页面不在同一来源")
        response = self.driver.execute_async_script(_FETCH, url, body, headers)
        if response.get("status") != 200 or response.get("invalid"):
            raise SellerCenterError(f"沃尔玛请求失败（HTTP {response.get('status')} 或响应非 JSON）")
        return response["data"]
