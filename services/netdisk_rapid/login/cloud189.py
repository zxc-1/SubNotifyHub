"""天翼云盘 App 扫码登录（天翼账号 PC 统一登录）。

流程：unifyLoginForPC 进入登录框拿 lt/reqId → appConf 取 paramId → getUUID 取二维码 → qrcodeLoginState 轮询 →
getSessionForPC 换签名会话（session_key/secret，转存暂存要用）→ ssoLogin 换网页 Cookie（COOKIE_LOGIN_USER，直链下载要用）。
"""

from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from core.logging import get_biz_logger_adapter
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
# 网页端登录入口：统一认证凭扫码确认时下发的 SSON 直接回调 callbackUnify，由它下发 COOKIE_LOGIN_USER。
_WEB_LOGIN = "https://cloud.189.cn/api/portal/loginUrl.action"
_WEB_LOGIN_PARAMS = {"redirectURL": "https://cloud.189.cn/web/redirect.html", "defaultSaveName": "3", "defaultSaveNameCheck": "uncheck"}
_WEB = "https://cloud.189.cn/"
# 与 cloud189_wire 签名请求使用的 PC 客户端参数保持一致。
_PC_SUFFIX = {"clientType": "TELEPC", "version": "7.2.4.0", "channelId": "web_cloud.189.cn"}
_SSO_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_MAX_SSO_HOPS = 8
# 诊断里只放形如 InvalidSessionKey 的上游错误码，其余响应内容一律不记。
_DIAG_CODE = re.compile(r"[A-Za-z0-9_.-]{1,64}")

biz = get_biz_logger_adapter(__name__)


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
    # 1) sessionKey → ssoLogin（tickstep/cloudpan189-api 的做法）。真机实测扫码会话会被接受，但整条跳转都不下发 Cookie。
    sso_trail = await _follow_within(client, _SSO, {"sessionKey": state["session_key"], "redirectUrl": "main.action#recycle"})
    cookie = _login_user_cookie(client)
    jar, web_trail = "-", []
    if not cookie:
        # 2) 网页端 SSO（ChenyangGao/p189client）：jar 里扫码确认时下发的 SSON 让统一认证直接回调网页端。
        jar = _jar_summary(client)
        web_trail = await _follow_within(client, _WEB_LOGIN, _WEB_LOGIN_PARAMS)
        cookie = _login_user_cookie(client)
    if not cookie:
        biz.warn(
            "天翼云盘扫码已确认，但没有拿到网页 Cookie（COOKIE_LOGIN_USER）：本次登录未保存。请重新扫码或改用手动填写 Cookie。"
            f"ssoLogin 逐跳：{' → '.join(sso_trail)}；网页 SSO 前{jar}；网页 SSO 逐跳：{' → '.join(web_trail)}"
        )
        return LoginPollResult("failed", message="天翼云盘已确认登录，但没有拿到网页 Cookie，请重新获取二维码")
    values = {"cookie": f"COOKIE_LOGIN_USER={cookie}", "session_key": state["session_key"], "session_secret": state["session_secret"]}
    return LoginPollResult("authorized", values=values)


def _login_user_cookie(client: httpx.AsyncClient) -> str:
    # 会话无效时 ssoLogin 回 400 并下发 Max-Age=0 的清除 Cookie，jar 里不会留下有效值。
    return cookie_pairs(jar_cookie_header(client, _WEB)).get("COOKIE_LOGIN_USER", "")


def _jar_summary(client: httpx.AsyncClient) -> str:
    """直说 jar 里有没有扫码确认时下发的 SSON，并按域列出 Cookie 名（不含值）。"""

    by_domain: dict[str, set[str]] = {}
    for cookie in client.cookies.jar:
        by_domain.setdefault(cookie.domain, set()).add(cookie.name)
    names = " ".join(f"{domain}[{','.join(sorted(found))}]" for domain, found in sorted(by_domain.items()))
    has_sson = any("SSON" in found for found in by_domain.values())
    return f"{'有' if has_sson else '没有'} SSON（Cookie 名：{names or '无'}）"


async def _follow_within(client: httpx.AsyncClient, url: str, params: dict[str, str] | None) -> list[str]:
    """在 189.cn 内跟完跳转，Cookie 由 jar 逐跳收下（参考实现都是跟完跳转再取）；返回逐跳诊断摘要。"""

    trail: list[str] = []
    for _ in range(_MAX_SSO_HOPS):
        try:
            response = await client.get(url, params=params, follow_redirects=False)
        except httpx.HTTPError as exc:
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", "cloud189 login request failed") from exc
        if response.status_code >= 500:
            raise NetdiskRapidError("NATIVE_PROVIDER_UPSTREAM_FAILED", "cloud189 login request failed")
        trail.append(_hop(response))
        location = response.headers.get("location")
        if response.status_code not in _SSO_REDIRECTS or not location:
            break
        target = response.url.join(location)
        within = https_within(str(target), "189.cn")
        if within is None:
            trail.append(f"跳出 189.cn 未跟随（{target.host}）")
            break
        # 后续跳转地址自带查询串；httpx 0.28 下传空 params 会把它清掉，必须传 None。
        url, params = within, None
    return trail


def _hop(response: httpx.Response) -> str:
    """单跳诊断：状态码、主机+路径、Set-Cookie 名（不含值），4xx 时附上游错误码；不带查询串（sessionKey 在里面）。"""

    names = []
    for header in response.headers.get_list("set-cookie"):
        name, _, rest = header.partition("=")
        cleared = rest.startswith(";") or not rest or "max-age=0" in rest.lower()
        names.append(f"{name.strip()}{'(清除)' if cleared else ''}")
    summary = f"{response.status_code} {response.url.host}{response.url.path} Set-Cookie=[{','.join(names) or '无'}]"
    if 400 <= response.status_code < 500 and "json" in response.headers.get("content-type", ""):
        code = _error_code(response)
        if code:
            summary += f" errorCode={code}"
    return summary


def _error_code(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return ""
    code = str(payload.get("errorCode") or payload.get("res_code") or "") if isinstance(payload, dict) else ""
    return code if _DIAG_CODE.fullmatch(code) else ""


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
