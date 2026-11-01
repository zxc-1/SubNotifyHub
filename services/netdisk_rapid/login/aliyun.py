"""阿里云盘 App 扫码登录（passport 网页扫码 → 官方 token 刷新）。

协议依据：foyoux/aligo ``core/Auth.py``；pancras-loe/115-station ``internal/api/aliyun.go``
（扫码 → auth.alipan.com 刷新 → user/get）。drive_id 取 resource_drive_id，与
``native/providers/aliyun_saved_wire.py`` 的取法一致（default_drive_id 现在指向备份盘）。
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from typing import Any

import httpx

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.login.base import LoginChallenge, LoginPollResult
from services.netdisk_rapid.native.providers.wire import request_json, require_mapping

_PASSPORT = "https://passport.aliyundrive.com/newlogin/qrcode"
_QUERY = {"appName": "aliyun_drive", "fromSite": "52"}
_TOKEN_URL = "https://auth.alipan.com/v2/account/token"
_USER_URL = "https://api.alipan.com/v2/user/get"
_STATUS = {"SCANED": "scanned", "EXPIRED": "expired", "CANCELED": "cancelled"}
_REFRESH_RE = re.compile(r'"refreshToken"\s*:\s*"([^"]+)"')


class AliyunQrLogin:
    provider_id = "aliyun"
    method = "qr"
    label = "阿里云盘 App 扫码"
    owned_fields = ("refresh_token", "access_token", "user_id", "drive_id")

    async def start(self, client: httpx.AsyncClient) -> LoginChallenge:
        raw = await request_json(client, "GET", f"{_PASSPORT}/generate.do", params={**_QUERY, "appEntrance": "web"}, provider="aliyun")
        data = _content_data(raw)
        code, ck, t = str(data.get("codeContent") or ""), str(data.get("ck") or ""), str(data.get("t") or "")
        if not code or not ck or not t:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "aliyun QR response is incomplete")
        return LoginChallenge(qr_content=code, state={"t": t, "ck": ck}, ttl_seconds=180)

    async def poll(self, client: httpx.AsyncClient, state: dict[str, Any]) -> LoginPollResult:
        raw = await request_json(client, "POST", f"{_PASSPORT}/query.do", params=_QUERY, data={"t": state["t"], "ck": state["ck"]}, provider="aliyun")
        data = _content_data(raw)
        status = str(data.get("qrCodeStatus") or "")
        if status == "CONFIRMED":
            return LoginPollResult("authorized", values=await _exchange(client, _refresh_from_biz_ext(data.get("bizExt"))))
        mapped = _STATUS.get(status, "pending")
        message = {"expired": "二维码已过期，请重新获取", "cancelled": "已在手机上取消登录"}.get(mapped)
        return LoginPollResult(mapped, message=message)


def _content_data(raw: object) -> dict[str, Any]:
    content = require_mapping(raw, "aliyun").get("content")
    data = content.get("data") if isinstance(content, dict) else None
    if not isinstance(data, dict):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "aliyun passport response is invalid")
    return data


def _refresh_from_biz_ext(biz_ext: object) -> str:
    try:
        text = base64.b64decode(str(biz_ext or ""), validate=False).decode("gb18030", errors="replace")
    except (binascii.Error, ValueError) as exc:
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "aliyun login result is invalid") from exc
    try:
        token = json.loads(text)["pds_login_result"]["refreshToken"]
    except (ValueError, KeyError, TypeError):
        match = _REFRESH_RE.search(text)  # 昵称偶有乱码导致 JSON 解析失败时只取 refreshToken
        token = match.group(1) if match else ""
    if not token:
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "aliyun login result has no refresh token")
    return str(token)


async def _exchange(client: httpx.AsyncClient, refresh: str) -> dict[str, str]:
    # 扫码得到的 refresh_token 立即在官方端点轮换一次，拿到可用的 access_token 与 drive。
    token = require_mapping(
        await request_json(client, "POST", _TOKEN_URL, json={"grant_type": "refresh_token", "refresh_token": refresh}, provider="aliyun"), "aliyun"
    )
    access = str(token.get("access_token") or "")
    user = require_mapping(await request_json(client, "POST", _USER_URL, headers={"Authorization": f"Bearer {access}"}, json={}, provider="aliyun"), "aliyun")
    drive = user.get("resource_drive_id") or user.get("default_drive_id") or token.get("default_drive_id")
    return {
        "refresh_token": str(token.get("refresh_token") or refresh),
        "access_token": access,
        "user_id": str(token.get("user_id") or user.get("user_id") or ""),
        "drive_id": str(drive or ""),
    }


__all__ = ["AliyunQrLogin"]
