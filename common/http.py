"""Shared JSON transport and required environment settings."""
import json
import os
from urllib.request import Request, urlopen


def get_json(url, headers=None, body=None, *, open_request=urlopen):
    headers = {"Accept": "application/json", **(headers or {})}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    with open_request(Request(url, data, headers), timeout=35) as response:
        return json.load(response, parse_float=str)


def required(key):
    value = os.environ.get(key)
    if not value:
        raise ValueError(f"请设置 {key}")
    return value
