"""百度网盘 App 扫码登录（百度通行证网页扫码）。

流程：getqrcode 取官方二维码图 → channel/unicast 长轮询扫码事件 → 用确认事件里的临时 BDUSS
调 qrbdusslogin 换正式登录 Cookie → 访问网盘首页走完 SSO 跳转拿到网盘域的 STOKEN。
unicast 无事件时会挂起约 30 秒后返回 errno=1，这是正常的「继续等待」。
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any
from urllib.parse import urlsplit

import httpx

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.login.base import LoginChallenge, LoginPollResult
from services.netdisk_rapid.login.web import checked, cookie_pairs, follow_within, get_checked, https_within, jar_cookie_header
from services.netdisk_rapid.native.providers.wire import request_json

_PASSPORT = "https://passport.baidu.com"
_GETQRCODE = f"{_PASSPORT}/v2/api/getqrcode"
_UNICAST = f"{_PASSPORT}/channel/unicast"
_BDUSS_LOGIN = f"{_PASSPORT}/v3/login/main/qrbdusslogin"
_PAN_HOME = "https://pan.baidu.com/disk/home"
_AUTH = f"{_PASSPORT}/v3/login/api/auth/?return_type=5&tpl=netdisk&u={_PAN_HOME}"
_HEADERS = {"Referer": "https://pan.baidu.com/"}
# 长轮询读超时要盖过百度约 30 秒的挂起时间；前端轮询超时相应放宽到 45 秒。
_LONG_POLL_TIMEOUT = httpx.Timeout(10.0, read=35.0)
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_MAX_PNG_BYTES = 256 * 1024
_MANUAL_HINT = "百度网盘已确认登录，但没有拿到网盘 Cookie，请改用手动填写"
_REJECTED_HINT = "百度网盘已确认登录，但网盘没有接受这份 Cookie，请改用手动填写"
_LOGIN_STATUS = "https://pan.baidu.com/api/loginStatus"


class BaiduQrLogin:
    provider_id = "baidu"
    method = "qr"
    label = "百度网盘 App 扫码"
    # 换号时连同账号绑定的官方令牌一起清掉；客户端材料与临时目录属于配置，不动。
    owned_fields = ("cookie", "access_token", "refresh_token")

    async def start(self, client: httpx.AsyncClient) -> LoginChallenge:
        gid = str(uuid.uuid4()).upper()
        now = _ms()
        params = {"lp": "pc", "qrloginfrom": "pc", "gid": gid, "apiver": "v3", "tt": now, "tpl": "netdisk", "_": now}
        payload = _jsonp((await _get(client, _GETQRCODE, params=params)).text)
        sign, imgurl = _text(payload.get("sign")), _text(payload.get("imgurl"))
        if payload.get("errno") not in (0, "0") or not sign or not imgurl:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu QR response is incomplete")
        png = (await _get(client, _image_url(imgurl))).content
        if not png.startswith(_PNG_MAGIC) or len(png) > _MAX_PNG_BYTES:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu QR image is invalid")
        return LoginChallenge(qr_png=png, state={"sign": sign, "gid": gid}, ttl_seconds=180)

    async def poll(self, client: httpx.AsyncClient, state: dict[str, Any]) -> LoginPollResult:
        # 确认事件只推送一次：拿到临时 BDUSS 后存进 state，交换失败重试时不再等扫码。
        if not state.get("bduss"):
            waiting = await _wait_event(client, state)
            if waiting is not None:
                return waiting
        return await _exchange(client, state["bduss"])


async def _wait_event(client: httpx.AsyncClient, state: dict[str, Any]) -> LoginPollResult | None:
    now = _ms()
    params = {"channel_id": state["sign"], "tpl": "netdisk", "gid": state["gid"], "callback": "", "apiver": "v3", "tt": now, "_": now}
    try:
        response = await client.get(_UNICAST, params=params, headers=_HEADERS, timeout=_LONG_POLL_TIMEOUT, follow_redirects=False)
    except httpx.ReadTimeout:
        # 长轮询窗口内没有新事件（与百度网页端行为一致），继续等待。
        return _waiting(state)
    except httpx.HTTPError as exc:
        raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", "baidu passport request failed") from exc
    event = _event(_jsonp(checked(response, provider="baidu").text))
    if event is None:
        return _waiting(state)
    status = _as_int(event.get("status"))
    if status == 0:
        bduss = _text(event.get("v"))
        if not bduss:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu QR confirmation is incomplete")
        state["bduss"] = bduss
        return None
    if status == 1:
        state["scanned"] = True
    elif status == 2:
        return LoginPollResult("cancelled", message="已在手机上取消登录")
    return _waiting(state)


async def _exchange(client: httpx.AsyncClient, bduss: str) -> LoginPollResult:
    now = _ms()
    params = {"v": now, "bduss": bduss, "u": _PAN_HOME, "loginVersion": "v4", "qrcode": "1", "tpl": "netdisk", "apiver": "v3", "tt": now, "alg": "v3"}
    await _get(client, _BDUSS_LOGIN, params=params)
    # 网盘首页会经通行证 SSO 跳回并下发网盘域 STOKEN；没拿到时再显式走一次 auth 跳转。
    await follow_within(client, _PAN_HOME, domain="baidu.com", provider="baidu", headers=_HEADERS)
    cookie = jar_cookie_header(client, _PAN_HOME)
    if "STOKEN" not in cookie_pairs(cookie):
        await follow_within(client, _AUTH, domain="baidu.com", provider="baidu", headers=_HEADERS)
        cookie = jar_cookie_header(client, _PAN_HOME)
    if not {"BDUSS", "STOKEN"} <= set(cookie_pairs(cookie)):
        return LoginPollResult("failed", message=_MANUAL_HINT)
    if not await _netdisk_accepts(client, cookie):
        return LoginPollResult("failed", message=_REJECTED_HINT)
    return LoginPollResult("authorized", values={"cookie": cookie})


async def _netdisk_accepts(client: httpx.AsyncClient, cookie: str) -> bool:
    # 与转存取 bdstoken 用同一个接口：拿不到 bdstoken 的 Cookie 存下来也转存不了。
    # 网盘拒绝或返回非 JSON 视为不认；5xx、限流、网络错误照常抛出，由轮询重试交换。
    try:
        raw = await request_json(
            client,
            "GET",
            _LOGIN_STATUS,
            headers={**_HEADERS, "Cookie": cookie},
            params={"clienttype": "1", "web": "1", "channel": "web", "version": "0"},
            provider="baidu",
        )
    except NetdiskRapidError as exc:
        if exc.code in ("NATIVE_AUTH_REQUIRED", "NATIVE_PROVIDER_RESPONSE_INVALID"):
            return False
        raise
    info = raw.get("login_info") if isinstance(raw, dict) else None
    return isinstance(info, dict) and bool(_text(info.get("bdstoken")))


async def _get(client: httpx.AsyncClient, url: str, *, params: dict[str, str] | None = None) -> httpx.Response:
    return await get_checked(client, url, provider="baidu", params=params, headers=_HEADERS)


def _image_url(imgurl: str) -> str:
    url = https_within(imgurl if "://" in imgurl else f"https://{imgurl}", "baidu.com")
    if url is None or urlsplit(url).hostname != "passport.baidu.com":
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu QR image URL is not trusted")
    return url


def _jsonp(text: str) -> dict[str, Any]:
    start, end = text.find("{"), text.rfind("}")
    try:
        value = json.loads(text[start : end + 1]) if 0 <= start < end else None
    except ValueError:
        value = None
    if not isinstance(value, dict):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu passport returned an invalid response")
    return value


def _event(payload: dict[str, Any]) -> dict[str, Any] | None:
    if payload.get("errno") not in (0, "0"):
        return None
    raw = payload.get("channel_v")
    try:
        event = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        event = None
    if not isinstance(event, dict):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu QR login event is invalid")
    return event


def _waiting(state: dict[str, Any]) -> LoginPollResult:
    return LoginPollResult("scanned" if state.get("scanned") else "pending")


def _as_int(value: object) -> int | None:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _ms() -> str:
    return str(int(time.time() * 1000))


__all__ = ["BaiduQrLogin"]
