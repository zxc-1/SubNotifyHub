"""光鸭网盘 App 扫码登录（账号中心设备码授权，RFC 8628）。

二维码内容是账号中心的 ``verification_uri_complete``；手机确认后用 device_code 换取令牌。
设备号在一次登录内固定，并随凭据保存，后续请求的 ``Did`` 头与签发令牌的设备一致。
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.login.base import LoginChallenge, LoginPollResult
from services.netdisk_rapid.native.providers.guangya_wire import GuangyaWireClient, account_center_headers
from services.netdisk_rapid.native.providers.wire import request_json, require_mapping

_ACCOUNT = "https://account.guangyapan.com/v1/auth"
_CLIENT_ID = GuangyaWireClient.client_id_default
_DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
_PENDING = frozenset({"authorization_pending", "slow_down"})
_TERMINAL = {
    "access_denied": ("cancelled", "已在手机上拒绝登录"),
    "expired_token": ("expired", "二维码已过期，请重新获取"),
    "invalid_grant": ("expired", "二维码已过期，请重新获取"),
}


class GuangyaQrLogin:
    provider_id = "guangya"
    method = "qr"
    label = "光鸭网盘 App 扫码"
    owned_fields = ("access_token", "refresh_token", "client_id", "device_id", "user_id")

    async def start(self, client: httpx.AsyncClient) -> LoginChallenge:
        device_id = uuid.uuid4().hex
        payload = require_mapping(
            await request_json(
                client,
                "POST",
                f"{_ACCOUNT}/device/code",
                headers=account_center_headers(device_id),
                json={"client_id": _CLIENT_ID, "scope": "user"},
                provider="guangya",
            ),
            "guangya",
        )
        device_code = _text(payload.get("device_code"))
        content = _text(payload.get("verification_uri_complete"))
        if not device_code or not content.startswith("https://"):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya device code response is incomplete")
        state = {"device_code": device_code, "device_id": device_id}
        return LoginChallenge(qr_content=content, state=state, ttl_seconds=_ttl(payload.get("expires_in")))

    async def poll(self, client: httpx.AsyncClient, state: dict[str, Any]) -> LoginPollResult:
        payload = require_mapping(
            await request_json(
                client,
                "POST",
                f"{_ACCOUNT}/token",
                headers=account_center_headers(state["device_id"]),
                json={"client_id": _CLIENT_ID, "grant_type": _DEVICE_GRANT, "device_code": state["device_code"]},
                provider="guangya",
                # 设备码轮询按 RFC 8628 用 4xx + error 字段表达「待确认 / 已拒绝 / 已过期」。
                allow_status={400, 401},
            ),
            "guangya",
        )
        error = _text(payload.get("error"))
        if error in _PENDING:
            return LoginPollResult("pending")
        if error:
            status, message = _TERMINAL.get(error, ("failed", "光鸭网盘拒绝了本次登录，请重新获取二维码"))
            return LoginPollResult(status, message=message)  # type: ignore[arg-type]
        access_token = _text(payload.get("access_token"))
        if not access_token:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya token response is incomplete")
        values = {
            "access_token": access_token,
            "refresh_token": _text(payload.get("refresh_token")),
            "client_id": _CLIENT_ID,
            "device_id": state["device_id"],
            "user_id": _text(payload.get("sub") or payload.get("user_id")),
        }
        return LoginPollResult("authorized", values=values)


def _ttl(value: object) -> int:
    try:
        seconds = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 120
    return min(max(seconds, 30), 900)


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


__all__ = ["GuangyaQrLogin"]
