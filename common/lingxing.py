"""Authentication headers shared by Lingxing web API clients."""
from common.http import required


def lingxing_headers(prefix="LINGXING_"):
    return {
        "auth-token": required(prefix + "AUTH_TOKEN"),
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Origin": "https://www.lingxingerp.com",
        "Referer": "https://www.lingxingerp.com/",
        **{header: required(prefix + env) for header, env in {
            "x-ak-company-id": "COMPANY_ID", "x-ak-env-key": "ENV_KEY",
            "x-ak-uid": "UID", "x-ak-version": "VERSION", "x-ak-zid": "ZID",
        }.items()},
    }
