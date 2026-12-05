"""HDHive authentication: login + token lifecycle.

We intentionally optimize for robustness:
- HDHive is a Next.js app using Server Actions; deploys can change actionIds.
- Login is sensitive to request fingerprint (router state tree, redirect, UA).

Goal:
  For most deploy changes, we self-heal automatically: token missing ->
  invalidate caches -> re-discover actionId -> retry with alternative
  fingerprints.
"""

from __future__ import annotations

import base64
import json
import threading
import time
from dataclasses import dataclass
from typing import Any, Optional, Tuple

import httpx

from core.log_helper import log_helper
from core.logging import get_biz_logger
from core.suppress import suppress
from ports.settings_provider import get_settings

from .constants import HDHIVE_BASE_URL
from .login_action import (
    build_router_state_tree_for_login_variant,
    get_last_good_login_fingerprint,
    get_login_action_id,
    invalidate_login_action_id_cache,
    set_last_good_login_fingerprint,
)

biz = get_biz_logger(__name__)

_lock = threading.Lock()
_cached_token: Optional[str] = None
_cached_exp: float = 0.0
_cached_signed_auth_context: Optional["HDHiveSignedAuthContext"] = None


UA_DESKTOP = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0 Safari/537.36"
UA_MOBILE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Mobile/15E148 Safari/604.1"


@dataclass(frozen=True)
class _LoginDiag:
    ok: bool
    status_code: int | None
    content_type: str
    cookie_keys: list[str]
    set_cookie_keys: list[str]
    action_id_prefix: str
    action_id_source: str
    router_tree_kind: str
    ua_kind: str
    redirect_path: str
    response_preview: str


@dataclass(frozen=True)
class HDHiveSignedAuthContext:
    token: str
    cookies: dict[str, str]
    bind_token: str
    user_id: str


class _LoginPageNotRecognized(Exception):
    """预热 GET /login 拿到的不是 HDHive 的登录页：这次不发账号密码。换指纹只影响登录请求本身，重试也一样，整次登录直接结束。"""

    def __init__(self, reason: str, *, hint: str, status_code: int | None = None, error: BaseException | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.hint = hint
        self.status_code = status_code
        self.error = error


# 最近一次登录因为登录页不对而没发账号密码的说明；会话建不起来时拿来告诉用户（每次登录开始时清空）
_login_block_reason = ""

_CLOUDFLARE_CHALLENGE_MARKERS = ("/cdn-cgi/challenge-platform/", "cf-chl", "Just a moment...")
_CLOUDFLARE_HINT = "这是网站开的人机验证，机器人过不去，暂时只能在浏览器里用 HDHive"


def login_block_reason() -> str:
    return _login_block_reason


def _check_site_hint() -> str:
    return f"用浏览器打开 {HDHIVE_BASE_URL} 确认网站正常后重试"


def _login_page_refusal(response: httpx.Response) -> tuple[str, str] | None:
    """预热拿到的像不像 HDHive 的登录页，不像就返回（原因，建议）。

    HDHive 是 Next.js 应用，登录走 Server Action，真登录页一定引用 /_next/ 的脚本；停放页、
    Cloudflare 人机验证页、报错页都没有，这时发了账号密码也登录不了，只会把它们交给别人。
    """

    status = int(response.status_code)
    text = response.text or ""
    challenged = str(response.headers.get("cf-mitigated") or "").strip().lower() == "challenge"
    if challenged or (status in (403, 429, 503) and any(marker in text for marker in _CLOUDFLARE_CHALLENGE_MARKERS)):
        return f"被 Cloudflare 人机验证挡住（HTTP {status}）", _CLOUDFLARE_HINT
    if not 200 <= status < 300:
        return f"登录页返回 HTTP {status}", _check_site_hint()
    if "/_next/" not in text:
        return "打开的不是 HDHive 的登录页（页面里没有 /_next/ 脚本，域名可能已停放或换了）", _check_site_hint()
    return None


@log_helper
def _report_login_page_blocked(blocked: _LoginPageNotRecognized, *, username: str) -> None:
    global _login_block_reason
    _login_block_reason = f"{blocked.reason}，没有发登录请求。建议：{blocked.hint}"
    error_fields: dict[str, Any] = {}
    if blocked.error is not None:
        error_fields = {"错误类型": type(blocked.error).__name__, "错误": str(blocked.error)}
    biz.fail(
        f"❌ HDHive 登录页不对：{blocked.reason}。为了不把账号密码发到别的网站，没有发登录请求。建议：{blocked.hint}。",
        用户=username,
        地址=f"{HDHIVE_BASE_URL}/login",
        状态码=blocked.status_code,
        **error_fields,
    )


def _token_cookie_name() -> str:
    s = get_settings()
    raw = str(getattr(s, "HDHIVE_TOKEN_COOKIE_NAME", "token") or "token").strip()
    return raw or "token"


def build_token_cookies(token: str) -> dict[str, str]:
    return {_token_cookie_name(): token}


def _compact_json(v) -> str:
    return json.dumps(v, separators=(",", ":"), ensure_ascii=False)


def _safe_preview(text: str, *, limit: int = 120) -> str:
    t = (text or "").strip().replace("\n", " ").replace("\r", " ")
    if len(t) > limit:
        t = t[:limit] + "…"
    return t


def _safe_login_response_preview(response_text: str, *, bind_token: str) -> str:
    redacted = (response_text or "").replace(bind_token, "[REDACTED]") if bind_token else (response_text or "")
    if "bindSecret" in redacted:
        return "HDHive login response contained bindSecret: [REDACTED]"
    return _safe_preview(redacted)


def _extract_set_cookie_keys(resp: httpx.Response) -> list[str]:
    try:
        vals = resp.headers.get_list("set-cookie")
    except Exception:
        v = resp.headers.get("set-cookie")
        vals = [v] if v else []
    out: list[str] = []
    for s in vals:
        if not s:
            continue
        try:
            k = s.split("=", 1)[0].strip()
            if k:
                out.append(k)
        except Exception:
            continue
    # Dedup while keeping order
    seen = set()
    uniq: list[str] = []
    for k in out:
        if k in seen:
            continue
        seen.add(k)
        uniq.append(k)
    return uniq


def _get_credentials() -> Tuple[Optional[str], Optional[str]]:
    """Return one set of credentials for HDHive features (multi-account only).

    We use the first valid account from HDHIVE_ACCOUNTS.
    """

    s = get_settings()
    raw = str(getattr(s, "HDHIVE_ACCOUNTS", "") or "").strip()
    if not raw:
        return (None, None)

    try:
        data = json.loads(raw)
    except Exception as e:
        biz.warn_once(
            "⚠️ HDHive 账号配置解析失败：HDHIVE_ACCOUNTS 不是合法 JSON，将无法自动登录。建议：在管理后台『账号管理』重新保存账号列表。",
            key="hdhive:accounts_parse_failed",
            配置项="HDHIVE_ACCOUNTS",
            # 原文含账号密码，只记长度/类型
            长度=len(raw),
            错误类型=type(e).__name__,
            exc=e,
        )
        return (None, None)

    items = [data] if isinstance(data, dict) else (data if isinstance(data, list) else [])
    for it in items:
        if not isinstance(it, dict):
            continue
        u = str(it.get("username") or it.get("user") or "").strip()
        p = str(it.get("password") or it.get("pass") or "").strip()
        if u and p:
            return (u, p)
    return (None, None)


def _decode_flight_value(raw: str) -> Any:
    value: Any = raw
    for _ in range(2):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            break
    return value


def _find_login_bind_token(value: Any) -> str:
    if isinstance(value, dict):
        bind_token = value.get("bindSecret")
        if isinstance(bind_token, str) and bind_token:
            return bind_token
        for nested in value.values():
            found = _find_login_bind_token(nested)
            if found:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = _find_login_bind_token(nested)
            if found:
                return found
    return ""


def _extract_login_bind_token(response_text: str) -> str:
    for line in (response_text or "").splitlines():
        _segment, separator, raw = line.strip().partition(":")
        if not separator:
            continue
        value = _decode_flight_value(raw.strip())
        bind_token = _find_login_bind_token(value)
        if bind_token:
            return bind_token
    return ""


def _parse_jwt_exp(token: str) -> float:
    try:
        payload_b64 = token.split(".")[1]
        padding = 4 - len(payload_b64) % 4
        if padding != 4:
            payload_b64 += "=" * padding
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
        return float(payload.get("exp", 0))
    except Exception as e:
        biz.warn_once("ℹ️ 解析 JWT exp 失败，使用默认过期时间。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return time.time() + 3600


def _user_id_from_cookies(cookies: dict[str, str]) -> str:
    value = str(cookies.get("hdh_uid") or "").strip()
    if value.isdigit() and int(value) > 0:
        return value

    token = str(cookies.get(_token_cookie_name()) or cookies.get("token") or "").strip()
    parts = token.split(".")
    if len(parts) < 2:
        return "0"
    try:
        payload_b64 = parts[1]
        payload_b64 += "=" * ((4 - len(payload_b64) % 4) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
    except Exception:
        return "0"

    for candidate in (payload.get("user_id"), payload.get("sub")) if isinstance(payload, dict) else ():
        if isinstance(candidate, int) and candidate > 0:
            return str(candidate)
        if isinstance(candidate, str) and candidate.isdigit() and int(candidate) > 0:
            return candidate
    return "0"


def _do_login_once_with_bind_token(
    *,
    username: str,
    password: str,
    action_id: str,
    action_id_source: str,
    router_tree_kind: str,
    ua_kind: str,
    redirect_path: str,
    timeout_sec: float,
) -> tuple[Optional[str], dict[str, str], str, _LoginDiag]:
    """Execute one login attempt and return token, cookies, bind token, and diagnostics."""

    ua = UA_DESKTOP if ua_kind == "desktop" else UA_MOBILE
    tree = build_router_state_tree_for_login_variant(router_tree_kind)
    token_cookie = _token_cookie_name()

    # Base headers for Server Action.
    headers = {
        "User-Agent": ua,
        "Accept": "text/x-component",
        "Next-Action": action_id,
        "Origin": HDHIVE_BASE_URL,
        "Content-Type": "text/plain;charset=UTF-8",
        "Referer": f"{HDHIVE_BASE_URL}/login?redirect={redirect_path}",
    }
    if tree:
        headers["Next-Router-State-Tree"] = tree

    # We also preheat GET /login to obtain csrf/session cookies.
    cookies_out: dict[str, str] = {}

    with httpx.Client(headers=headers, timeout=timeout_sec, follow_redirects=False) as c:
        # 预热页认不出是 HDHive 的登录页就不发账号密码（停放页、Cloudflare 人机验证页、打不开）
        try:
            preheat = c.get(
                f"{HDHIVE_BASE_URL}/login",
                params={"redirect": redirect_path},
                headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"},
            )
        except Exception as e:
            raise _LoginPageNotRecognized(f"登录页打不开（{type(e).__name__}）", hint=_check_site_hint(), error=e) from e
        refusal = _login_page_refusal(preheat)
        if refusal:
            reason, hint = refusal
            raise _LoginPageNotRecognized(reason, hint=hint, status_code=int(preheat.status_code))

        resp = c.post(
            f"{HDHIVE_BASE_URL}/login",
            params={"redirect": redirect_path},
            content=_compact_json(
                [
                    {
                        "username": username,
                        "password": base64.b64encode(password.encode("utf-8")).decode("ascii"),
                        "password_transport": "base64",
                    },
                    redirect_path,
                ]
            ),
        )

        # Collect cookies that might be needed by other calls.
        try:
            for k in resp.cookies.keys():
                v = resp.cookies.get(k)
                if v:
                    cookies_out[str(k)] = str(v)
        except Exception:
            cookies_out = {}

    token = cookies_out.get(token_cookie) or None
    bind_token = _extract_login_bind_token(resp.text)
    diag = _LoginDiag(
        ok=bool(token),
        status_code=int(resp.status_code) if hasattr(resp, "status_code") else None,
        content_type=str(resp.headers.get("content-type") or ""),
        cookie_keys=sorted(list(cookies_out.keys())),
        set_cookie_keys=_extract_set_cookie_keys(resp),
        action_id_prefix=str(action_id)[:10] + "…",
        action_id_source=str(action_id_source),
        router_tree_kind=str(router_tree_kind),
        ua_kind=str(ua_kind),
        redirect_path=str(redirect_path),
        response_preview=_safe_login_response_preview(resp.text, bind_token=bind_token),
    )
    return token, cookies_out, bind_token, diag


def _do_login_once(
    *,
    username: str,
    password: str,
    action_id: str,
    action_id_source: str,
    router_tree_kind: str,
    ua_kind: str,
    redirect_path: str,
    timeout_sec: float,
) -> tuple[Optional[str], dict[str, str], _LoginDiag]:
    """Backward-compatible login attempt without secure-session metadata."""

    token, cookies, _bind_token, diag = _do_login_once_with_bind_token(
        username=username,
        password=password,
        action_id=action_id,
        action_id_source=action_id_source,
        router_tree_kind=router_tree_kind,
        ua_kind=ua_kind,
        redirect_path=redirect_path,
        timeout_sec=timeout_sec,
    )
    return token, cookies, diag


def _build_login_strategies(*, prefer_fp: Optional[dict], redirect_path: str) -> list[dict]:
    """Return ordered list of login attempt strategies (fingerprints)."""

    strategies: list[dict] = []

    def _add(router_tree_kind: str, ua_kind: str, redirect: str) -> None:
        strategies.append({"router_tree_kind": router_tree_kind, "ua_kind": ua_kind, "redirect_path": redirect})

    if prefer_fp:
        try:
            _add(
                str(prefer_fp.get("router_tree_kind") or "auth_safe"),
                str(prefer_fp.get("ua_kind") or "desktop"),
                str(prefer_fp.get("redirect_path") or redirect_path),
            )
        except Exception as exc:
            suppress(site="hdhive_auth:add_preferred_fingerprint", exc=exc, logger=biz, fallback=None)

    # Primary: match HAR-like fingerprint.
    _add("auth_safe", "desktop", redirect_path)
    # Alternative group in case deploy uses (app) for /login.
    _add("app_safe", "desktop", redirect_path)
    # Some deploys accept encoded parentheses.
    _add("auth_encoded", "desktop", redirect_path)
    # Some deploys ignore tree; try omitting.
    _add("none", "desktop", redirect_path)
    # Mobile UA can pass different challenges.
    _add("auth_safe", "mobile", redirect_path)
    _add("none", "mobile", redirect_path)
    # Fallback redirect paths (rare but helps when /user/dashboard is gated).
    if redirect_path != "/":
        _add("auth_safe", "desktop", "/")
        _add("none", "desktop", "/")

    # Dedup
    seen = set()
    uniq: list[dict] = []
    for st in strategies:
        k = (st["router_tree_kind"], st["ua_kind"], st["redirect_path"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(st)
    return uniq


def _do_login_with_bind_token(
    username: str,
    password: str,
    *,
    redirect_path: str = "/user/dashboard",
) -> tuple[Optional[str], dict[str, str], str]:
    """Robust login with self-heal and multiple fingerprints.

    Returns (token, cookies, bind_token). Token may be None.
    """

    global _login_block_reason
    _login_block_reason = ""
    s = get_settings()
    timeout = float(getattr(s, "HDHIVE_LOGIN_TIMEOUT_SEC", 20.0) or 20.0)
    timeout = max(8.0, min(timeout, 60.0))

    prefer_fp = get_last_good_login_fingerprint()

    # Two rounds:
    #  - round0: use current actionId
    #  - round1: force refresh actionId (invalidate cache + discovery)
    rounds = [False, True]
    last_diag: _LoginDiag | None = None

    for force_refresh in rounds:
        action_id_source = "override" if str(getattr(s, "HDHIVE_LOGIN_ACTION_ID_OVERRIDE", "") or "").strip() else "discovery"
        action_id = get_login_action_id(force_refresh=force_refresh)

        strategies = _build_login_strategies(prefer_fp=prefer_fp, redirect_path=redirect_path)
        for idx, st in enumerate(strategies, start=1):
            try:
                token, cookies, bind_token, diag = _do_login_once_with_bind_token(
                    username=username,
                    password=password,
                    action_id=action_id,
                    action_id_source=(action_id_source + ("_force" if force_refresh else "")),
                    router_tree_kind=str(st["router_tree_kind"]),
                    ua_kind=str(st["ua_kind"]),
                    redirect_path=str(st["redirect_path"]),
                    timeout_sec=timeout,
                )
            except _LoginPageNotRecognized as blocked:
                _report_login_page_blocked(blocked, username=username)
                return None, {}, ""
            last_diag = diag
            if token:
                # Learn successful fingerprint.
                set_last_good_login_fingerprint(
                    {
                        "ts": int(time.time()),
                        "router_tree_kind": diag.router_tree_kind,
                        "ua_kind": diag.ua_kind,
                        "redirect_path": diag.redirect_path,
                        "action_id_prefix": diag.action_id_prefix,
                        "action_id_source": diag.action_id_source,
                        "token_cookie": _token_cookie_name(),
                    }
                )
                biz.ok(
                    "✅ HDHive 登录成功：已获取有效 token，可继续解析/解锁/签到。无需操作。",
                    用户=username,
                    try_no=idx,
                    指纹=f"{diag.router_tree_kind}/{diag.ua_kind}",
                    redirect=diag.redirect_path,
                )
                return token, cookies, bind_token

            # Token missing: if this looks like "action changed", invalidate and allow next round.
            biz.warn(
                "⚠️ HDHive 登录未获取到 token：将继续尝试其它指纹/动作ID（自动自愈）。建议："
                "如持续失败请检查站点是否风控/验证码，或在后台配置 HDHIVE_LOGIN_ACTION_ID_OVERRIDE。",
                用户=username,
                try_no=idx,
                状态码=diag.status_code,
                content_type=diag.content_type,
                cookie_keys=diag.cookie_keys,
                set_cookie_keys=diag.set_cookie_keys,
                动作ID前缀=diag.action_id_prefix,
                动作ID来源=diag.action_id_source,
                router_tree=diag.router_tree_kind,
                ua=diag.ua_kind,
                redirect=diag.redirect_path,
                响应片段=diag.response_preview,
            )

        # End of strategies for this actionId
        if not force_refresh:
            # Invalidate cache and retry one more round with forced refresh.
            invalidate_login_action_id_cache()

    # All rounds failed
    if last_diag:
        biz.fail(
            "❌ HDHive 登录失败：多轮尝试后仍未获取到 token，无法建立会话。建议：1) "
            "浏览器确认登录无验证码/风控；2) 检查网络/代理；3) 从 HAR 抓取最新 Next-Action 填入 "
            "HDHIVE_LOGIN_ACTION_ID_OVERRIDE；4) 如站点改了 token cookie 名可设置 HDHIVE_TOKEN_COOKIE_NAME。",
            用户=username,
            状态码=last_diag.status_code,
            content_type=last_diag.content_type,
            cookie_keys=last_diag.cookie_keys,
            set_cookie_keys=last_diag.set_cookie_keys,
            动作ID前缀=last_diag.action_id_prefix,
            动作ID来源=last_diag.action_id_source,
            router_tree=last_diag.router_tree_kind,
            ua=last_diag.ua_kind,
            redirect=last_diag.redirect_path,
            响应片段=last_diag.response_preview,
        )
    else:
        biz.fail(
            "❌ HDHive 登录失败：未执行任何有效尝试，无法建立会话。建议：检查配置与网络后重试。",
            用户=username,
        )
    return None, {}, ""


def _do_login(username: str, password: str, *, redirect_path: str = "/user/dashboard") -> tuple[Optional[str], dict[str, str]]:
    """Backward-compatible login API without secure-session metadata."""

    token, cookies, _bind_token = _do_login_with_bind_token(
        username,
        password,
        redirect_path=redirect_path,
    )
    return token, cookies


def get_token(*, force_refresh: bool = False) -> Optional[str]:
    global _cached_token, _cached_exp, _cached_signed_auth_context

    with _lock:
        now = time.time()
        if not force_refresh and _cached_signed_auth_context and _cached_token and (_cached_exp - now) > 60:
            return _cached_token
        # 距过期不足 1 天则刷新
        if not force_refresh and _cached_token and (_cached_exp - now) > 86400:
            return _cached_token
        if force_refresh:
            _cached_token = None
            _cached_exp = 0.0
            _cached_signed_auth_context = None

        username, password = _get_credentials()
        if not username or not password:
            biz.warn_once(
                "⚠️ HDHive 未配置可用账号：无法登录获取 token。建议：在管理后台『账号管理』新增账号并保存（HDHIVE_ACCOUNTS）。",
                key="hdhive:no_credentials",
            )
            return None

        _cached_signed_auth_context = None
        token, _cookies = _do_login(username, password)
        if token:
            _cached_token = token
            _cached_exp = _parse_jwt_exp(token)
        return _cached_token


def get_signed_auth_context(*, force_refresh: bool = False) -> Optional[HDHiveSignedAuthContext]:
    """Return a cached login context suitable for the signed customer API."""

    global _cached_token, _cached_exp, _cached_signed_auth_context

    with _lock:
        now = time.time()
        if not force_refresh and _cached_signed_auth_context and (_cached_exp - now) > 60:
            cached = _cached_signed_auth_context
            return HDHiveSignedAuthContext(
                token=cached.token,
                cookies=dict(cached.cookies),
                bind_token=cached.bind_token,
                user_id=cached.user_id,
            )

        if force_refresh:
            _cached_token = None
            _cached_exp = 0.0
            _cached_signed_auth_context = None

        username, password = _get_credentials()
        if not username or not password:
            biz.warn_once(
                "⚠️ HDHive 未配置可用账号：无法建立签名 API 会话。建议：在管理后台『账号管理』新增账号并保存。",
                key="hdhive:no_credentials:signed_context",
            )
            return None

        token, cookies, bind_token = _do_login_with_bind_token(username, password, redirect_path="/")
        if not token or not bind_token:
            biz.warn(
                "⚠️ HDHive 登录未返回完整安全绑定信息：无法建立签名 API 会话。建议：完成账号安全验证后重试。",
                用户=username,
                有Token=bool(token),
                有绑定信息=bool(bind_token),
            )
            return None

        cookie_map = dict(cookies)
        cookie_map.update(build_token_cookies(token))
        user_id = _user_id_from_cookies(cookie_map)
        if user_id == "0":
            biz.warn(
                "⚠️ HDHive 登录信息缺少有效用户 ID：签名会话可能被服务端拒绝。建议：重新登录后重试。",
                用户=username,
                cookie_keys=sorted(cookie_map),
            )

        expires_at = _parse_jwt_exp(token)
        if expires_at <= now:
            expires_at = now + 3600
        context = HDHiveSignedAuthContext(
            token=token,
            cookies=cookie_map,
            bind_token=bind_token,
            user_id=user_id,
        )
        _cached_token = token
        _cached_exp = expires_at
        _cached_signed_auth_context = context
        return HDHiveSignedAuthContext(
            token=context.token,
            cookies=dict(context.cookies),
            bind_token=context.bind_token,
            user_id=context.user_id,
        )


def login_get_cookies(*, force_refresh: bool = False, redirect_path: str = "/user/dashboard") -> dict[str, str] | None:
    """Return cookies for multi-step flows (check-in), best-effort.

    - Returns None if login fails.
    - Never returns password.
    """

    if force_refresh:
        # clear_token() acquires _lock; call it before entering the lock to
        # avoid a non-reentrant lock deadlock on forced check-in refreshes.
        clear_token()

    with _lock:
        username, password = _get_credentials()
        if not username or not password:
            biz.warn_once(
                "⚠️ HDHive 未配置可用账号：无法登录获取 Cookie。建议：在管理后台『账号管理』新增账号并保存（HDHIVE_ACCOUNTS）。",
                key="hdhive:no_credentials:cookies",
            )
            return None

        token, cookies = _do_login(username, password, redirect_path=redirect_path)
        if not token:
            return None

        # Always include the token cookie.
        ck = dict(cookies)
        ck.update(build_token_cookies(token))
        return ck


def have_credentials() -> bool:
    u, p = _get_credentials()
    return bool(u and p)


def clear_token() -> None:
    global _cached_token, _cached_exp, _cached_signed_auth_context
    with _lock:
        _cached_token = None
        _cached_exp = 0.0
        _cached_signed_auth_context = None
