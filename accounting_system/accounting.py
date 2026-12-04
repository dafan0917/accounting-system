"""Authentication and paginated reads for the accounting system."""
import os
from urllib.parse import urlencode

from .http import get_json, required

ACCOUNT = "https://jiatianacc.com/admin-api"


class Accounting:
    def __init__(self):
        result = get_json(ACCOUNT + "/system/auth/login", body={
            "tenantName": os.environ.get("ACCOUNTING_TENANT_NAME", ""),
            "username": required("ACCOUNTING_USERNAME"),
            "password": required("ACCOUNTING_PASSWORD"),
            "rememberMe": True,
        })
        token = (result.get("data") or {}).get("accessToken")
        if result.get("code") != 0 or not token:
            raise RuntimeError(f"会计登录失败，业务状态码 {result.get('code')}")
        self.headers = {"authorization": f"Bearer {token}"}

    def pages(self, path, params=()):
        page, received = 1, 0
        while True:
            query = urlencode([*params, ("pageNo", page), ("pageSize", 100)])
            result = get_json(f"{ACCOUNT}{path}?{query}", self.headers)
            if result.get("code") != 0:
                raise RuntimeError(f"会计接口 {path} 返回状态码 {result.get('code')}")
            payload = result["data"]
            block = payload.get("data", payload)
            items = block["list"]
            total = int(block["total"])
            received += len(items)
            if received > total or (not items and received < total):
                raise RuntimeError(f"会计接口 {path} 分页记录数异常")
            yield from items
            if received == total:
                return
            page += 1

    def owners(self):
        return list(self.pages("/system/user/page"))
