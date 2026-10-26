"""123云盘 App 扫码登录（官方网页登录端点）。

协议依据：ChenyangGao/p123client ``login_qrcode_generate`` / ``login_qrcode_result``；
OpenListTeam/OpenList ``drivers/123``（结果 token 即网页端 ``Authorization: Bearer``）。
"""

from __future__ import annotations

from typing import Any

import httpx

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.login.base import LoginChallenge, LoginPollResult
from services.netdisk_rapid.native.providers.wire import nested_data, request_json, require_mapping

_BASE = "https://login.123pan.com/api/user/qr-code"
_HEADERS = {"platform": "web", "app-version": "3"}
# loginStatus：0 待扫码，1 已扫码，3 已确认（继续轮询直到 code=200），2 已拒绝，4 已过期。
_STATUS = {1: "scanned", 3: "scanned", 2: "cancelled", 4: "expired"}


class Pan123QrLogin:
    provider_id = "pan123"
    method = "qr"
    label = "123云盘 App 扫码"
    owned_fields = ("access_token", "auth_protocol")

    async def start(self, client: httpx.AsyncClient) -> LoginChallenge:
        payload = require_mapping(await request_json(client, "GET", f"{_BASE}/generate", headers=_HEADERS, provider="pan123"), "pan123")
        data = nested_data(payload, "pan123")
        uni_id, url = str(data.get("uniID") or ""), str(data.get("url") or "")
        if not uni_id or not url:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "pan123 QR response is incomplete")
        content = f"{url}?env=production&uniID={uni_id}&source=123pan&type=login"
        return LoginChallenge(qr_content=content, state={"uni_id": uni_id}, ttl_seconds=180)

    async def poll(self, client: httpx.AsyncClient, state: dict[str, Any]) -> LoginPollResult:
        payload = require_mapping(
            await request_json(client, "GET", f"{_BASE}/result", headers=_HEADERS, params={"uniID": state["uni_id"]}, provider="pan123"),
            "pan123",
        )
        data = nested_data(payload, "pan123")
        token = str(data.get("token") or "").strip()
        if payload.get("code") == 200 and token:
            return LoginPollResult("authorized", values={"access_token": token, "auth_protocol": "pan123_web"})
        status = _STATUS.get(_as_int(data.get("loginStatus")), "pending")
        message = {"cancelled": "已在手机上拒绝登录", "expired": "二维码已过期，请重新获取"}.get(status)
        return LoginPollResult(status, message=message)


def _as_int(value: object) -> int | None:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


__all__ = ["Pan123QrLogin"]
