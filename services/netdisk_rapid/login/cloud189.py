"""天翼云盘 App 扫码登录（天翼账号 PC 统一登录）。

流程：unifyLoginForPC 进入登录框拿 lt/reqId → appConf 取 paramId → getUUID 取二维码 → qrcodeLoginState 轮询 →
getSessionForPC 换签名会话（session_key/secret，转存暂存要用）→ ssoLogin 换网页 Cookie（COOKIE_LOGIN_USER，直链下载要用）。
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.login.base import LoginChallenge, LoginPollResult
from services.netdisk_rapid.login.web import cookie_pairs, follow_within, https_within, jar_cookie_header
from services.netdisk_rapid.native.providers.wire import request_json, require_mapping

_APP_ID = "9317140619"
_CLIENT_TYPE = "10020"
_RETURN_URL = "https://m.cloud.189.cn/zhuanti/2020/loginErrorPc/index.html"
_UNIFY = "https://cloud.189.cn/api/portal/unifyLoginForPC.action"
_LOGBOX = "https://open.e.189.cn/api/logbox/oauth2"
_SESSION = "https://api.cloud.189.cn/getSessionForPC.action"
_SSO = "https://cloud.189.cn/api/portal/ssoLogin.action"
_WEB = "https://cloud.189.cn/"
# 与 cloud189_wire 签名请求使用的 PC 客户端参数保持一致。
_PC_SUFFIX = {"clientType": "TELEPC", "version": "7.2.4.0", "channelId": "web_cloud.189.cn"}


class Cloud189QrLogin:
    provider_id = "cloud189"
    method = "qr"
    label = "天翼云盘 App 扫码"
    owned_fields = ("cookie", "session_key", "session_secret")

    async def start(self, client: httpx.AsyncClient) -> LoginChallenge:
        unify = {"appId": _APP_ID, "clientType": _CLIENT_TYPE, "returnURL": _RETURN_URL, "timeStamp": _ms()}
        landing = await follow_within(client, _UNIFY, domain="189.cn", provider="cloud189", params=unify)
        query = parse_qs(urlsplit(landing).query)
        lt, req_id = _first(query, "lt"), _first(query, "reqId")
        if not lt or not req_id:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "cloud189 login page is incomplete")
        headers = {"lt": lt, "reqId": req_id, "Referer": landing, "Origin": "https://open.e.189.cn"}
        conf = await _post(client, "appConf.do", headers, {"version": "2.0", "appKey": _APP_ID})
        data = conf.get("data") if isinstance(conf.get("data"), dict) else {}
        qr = await _post(client, "getUUID.do", headers, {"appId": _APP_ID})
        param_id, uuid_url, encryuuid = _text(data.get("paramId")), _text(qr.get("uuid")), _text(qr.get("encryuuid"))
        if not param_id or not encryuuid or https_within(uuid_url, "189.cn") != uuid_url:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "cloud189 QR response is incomplete")
        state = {
            "headers": headers,
            "param_id": param_id,
            "return_url": _text(data.get("returnUrl")) or _RETURN_URL,
            "uuid": uuid_url,
            "encryuuid": encryuuid,
        }
        return LoginChallenge(qr_content=uuid_url, state=state, ttl_seconds=180)

    async def poll(self, client: httpx.AsyncClient, state: dict[str, Any]) -> LoginPollResult:
        # 确认后的 redirectURL 与换到的会话都存进 state：后续步骤临时失败时只重试交换，不再等扫码。
        if not state.get("session_key"):
            if not state.get("redirect_url"):
                waiting = await _wait_confirm(client, state)
                if waiting is not None:
                    return waiting
            failed = await _session_for_pc(client, state)
            if failed is not None:
                return failed
        return await _web_cookie(client, state)


async def _wait_confirm(client: httpx.AsyncClient, state: dict[str, Any]) -> LoginPollResult | None:
    now = int(time.time() * 1000)
    form = {
        "appId": _APP_ID,
        "clientType": _CLIENT_TYPE,
        "returnUrl": state["return_url"],
        "paramId": state["param_id"],
        "uuid": state["uuid"],
        "encryuuid": state["encryuuid"],
        "date": time.strftime("%Y-%m-%d%H:%M:%S", time.localtime(now / 1000)) + f"{now % 1000:03d}",
        "timeStamp": str(now),
    }
    payload = await _post(client, "qrcodeLoginState.do", state["headers"], form)
    status = _as_int(payload.get("status"))
    if status == 0:
        redirect = _text(payload.get("redirectUrl"))
        if not redirect:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "cloud189 QR confirmation is incomplete")
        state["redirect_url"] = redirect
        return None
    if status == -11001:
        return LoginPollResult("expired", message="二维码已过期，请重新获取")
    if status == -11002:
        state["scanned"] = True
    return LoginPollResult("scanned" if state.get("scanned") else "pending")


async def _session_for_pc(client: httpx.AsyncClient, state: dict[str, Any]) -> LoginPollResult | None:
    params = {"redirectURL": state["redirect_url"], **_PC_SUFFIX, "rand": _ms()}
    raw = await request_json(
        client,
        "GET",
        _SESSION,
        headers={"Accept": "application/json;charset=UTF-8"},
        params=params,
        provider="cloud189",
        allow_status={400},
    )
    payload = require_mapping(raw, "cloud189")
    key, secret = _text(payload.get("sessionKey")), _text(payload.get("sessionSecret"))
    if payload.get("res_code") not in (None, 0, "0") or not key or not secret:
        # redirectURL 只能兑换一次：被拒绝后不再重试，提示重新扫码。
        state.pop("redirect_url", None)
        return LoginPollResult("failed", message="天翼云盘登录会话换取失败，请重新获取二维码")
    state["session_key"], state["session_secret"] = key, secret
    return None


async def _web_cookie(client: httpx.AsyncClient, state: dict[str, Any]) -> LoginPollResult:
    try:
        response = await client.get(_SSO, params={"sessionKey": state["session_key"], "redirectUrl": "main.action#recycle"}, follow_redirects=False)
    except httpx.HTTPError as exc:
        raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", "cloud189 login request failed") from exc
    if response.status_code >= 500:
        raise NetdiskRapidError("NATIVE_PROVIDER_UPSTREAM_FAILED", "cloud189 login request failed")
    # 会话无效时 ssoLogin 回 400 并下发 Max-Age=0 的清除 Cookie，jar 里不会留下有效值。
    cookie = cookie_pairs(jar_cookie_header(client, _WEB)).get("COOKIE_LOGIN_USER", "")
    if not cookie:
        return LoginPollResult("failed", message="天翼云盘已确认登录，但没有拿到网页 Cookie，请重新获取二维码")
    values = {"cookie": f"COOKIE_LOGIN_USER={cookie}", "session_key": state["session_key"], "session_secret": state["session_secret"]}
    return LoginPollResult("authorized", values=values)


async def _post(client: httpx.AsyncClient, action: str, headers: dict[str, str], form: dict[str, str]) -> dict[str, Any]:
    raw = await request_json(client, "POST", f"{_LOGBOX}/{action}", headers=headers, data=form, provider="cloud189")
    return dict(require_mapping(raw, "cloud189"))


def _first(query: dict[str, list[str]], key: str) -> str:
    values = query.get(key) or [""]
    return values[0].strip()


def _as_int(value: object) -> int | None:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _ms() -> str:
    return str(int(time.time() * 1000))


__all__ = ["Cloud189QrLogin"]
