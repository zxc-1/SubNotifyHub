from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.sanitization import redact_sensitive_text


class Pan115AndroidDirectClient:
    """115 Android download transport shell.

    The crypto is injected (``encrypt``/``decrypt``). This module deliberately
    does not implement the real RSA/ECDH transport; runtime wiring stays
    disabled until a supported crypto helper exists. The shell is still useful
    because proof-range code can consume any future direct URL client through
    the stable ``get_download_url_by_pickcode`` interface.
    """

    URL = "https://proapi.115.com/android/2.0/ufile/download"

    def __init__(self, *, http_client: Any, encrypt: Callable[[bytes], str], decrypt: Callable[[str], bytes]) -> None:
        self.http_client = http_client
        self.encrypt = encrypt
        self.decrypt = decrypt

    async def get_download_url_by_pickcode(self, pickcode: str, *, cookie: str) -> str:
        code = str(pickcode or "").strip()
        if not code:
            raise NetdiskRapidError("SOURCE_DIRECT_URL_INVALID", "pickcode is required")
        plain = json.dumps({"pick_code": code}, ensure_ascii=False).encode("utf-8")
        encrypted = self.encrypt(plain)
        response = await maybe_await(
            self.http_client.post(
                self.URL,
                data={"data": encrypted},
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Cookie": cookie,
                    "User-Agent": "Mozilla/5.0 115disk/99.99.99.99 115Browser/99.99.99.99 115wangpan_android/99.99.99.99",
                },
            )
        )
        await maybe_await(response.raise_for_status())
        outer = await maybe_await(response.json())
        if not isinstance(outer, dict) or not isinstance(outer.get("data"), str):
            raise NetdiskRapidError("SOURCE_DIRECT_URL_INVALID", "115 direct response is invalid")
        try:
            inner = json.loads(self.decrypt(str(outer["data"])).decode("utf-8"))
        except Exception as exc:
            raise NetdiskRapidError("SOURCE_DIRECT_URL_DECRYPT_FAILED", redact_sensitive_text(exc, extra_secrets=(cookie,))) from exc
        if not isinstance(inner, dict) or not isinstance(inner.get("url"), str) or not inner["url"].strip():
            raise NetdiskRapidError("SOURCE_DIRECT_URL_INVALID", "115 direct response has no url")
        return inner["url"].strip()
