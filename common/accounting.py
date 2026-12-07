"""Authentication and paginated reads for the accounting system."""
import os
from urllib.parse import urlencode

from .http import get_json, required

ACCOUNT = "https://jiatianacc.com/admin-api"


class Accounting:
    def __init__(self, *, base_url=ACCOUNT, token=None, credentials_prefix="ACCOUNTING_"):
        self.base_url = base_url.rstrip("/")
        if token:
            self.headers = {"authorization": f"Bearer {token}"}
            return
        result = get_json(self.base_url + "/system/auth/login", body={
            "tenantName": os.environ.get(credentials_prefix + "TENANT_NAME", ""),
            "username": required(credentials_prefix + "USERNAME"),
            "password": required(credentials_prefix + "PASSWORD"),
            "rememberMe": True,
        })
        token = (result.get("data") or {}).get("accessToken")
        if result.get("code") != 0 or not token:
            raise RuntimeError(f"会计登录失败，业务状态码 {result.get('code')}")
        self.headers = {"authorization": f"Bearer {token}"}

    def pages(self, path, params=(), *, page_size=100):
        for block in self.page_blocks(path, params, page_size=page_size):
            yield from block["list"]

    def page_blocks(self, path, params=(), *, page_size=100):
        page, received = 1, 0
        while True:
            query = urlencode([*params, ("pageNo", page), ("pageSize", page_size)])
            result = get_json(f"{self.base_url}{path}?{query}", self.headers)
            if result.get("code") != 0:
                raise RuntimeError(f"会计接口 {path} 返回状态码 {result.get('code')}")
            payload = result["data"]
            block = payload.get("data", payload)
            items = block["list"]
            total = int(block["total"])
            received += len(items)
            if received > total or (not items and received < total):
                raise RuntimeError(f"会计接口 {path} 分页记录数异常")
            yield block
            if received == total:
                return
            page += 1

    def owners(self):
        return list(self.pages("/system/user/page"))

    def collect_pages(self, path, params=(), *, page_size=100):
        data = {"list": [], "total": 0}
        for block in self.page_blocks(path, params, page_size=page_size):
            data["list"].extend(block["list"])
            data["total"] = int(block["total"])
            if "totalData" in block and data.get("totalData") is None:
                data["totalData"] = block["totalData"]
        return data
