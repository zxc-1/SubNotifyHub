"""HDHive HTTP client: session, Server Actions, legacy encrypt/decrypt.

关键变化（2026-03）：
- 补齐 Server Action 请求头（Origin/Referer/Next-Router-State-Tree 等），与 HAR 更一致。
- 将 404（Server action not found / 动作ID变更）纳入自愈重试：自动刷新动作ID并重试。
- encrypt/decrypt 动作ID支持 override + 自动识别 + 缓存（见 cipher_action.py）。

日志遵循 .kiro/specs/human-readable-logs：
- 不静默吞异常
- 失败给出建议与关键上下文
"""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

import httpx

from core.logging import get_biz_logger
from tg_bot.common.url_patterns import canonical_hdhive_url

from .auth import build_token_cookies, clear_token, get_token, login_block_reason
from .cipher_action import (
    get_decrypt_action_id,
    get_encrypt_action_id,
    invalidate_cipher_action_id_cache,
)
from .constants import HDHIVE_BASE_URL
from .errors import HDHiveActionResultUnclear, request_maybe_sent
from .resource_url_action import (
    get_resource_url_action_id,
    invalidate_resource_url_action_id_cache,
)
from .router_state import build_router_state_tree_for_path
from .unlock_action import (
    get_resource_unlock_action_id,
    invalidate_resource_unlock_action_id_cache,
)

biz = get_biz_logger(__name__)


def _get_session() -> Optional[httpx.Client]:
    token = get_token()
    if not token:
        return None
    c = httpx.Client(
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        },
        cookies=build_token_cookies(token),
        timeout=20.0,
        follow_redirects=False,
    )
    return c


@contextmanager
def _get_session_or_raise():
    """Yield an authenticated HTTP client and always close it."""

    c = _get_session()
    if not c:
        blocked = login_block_reason()
        if blocked:
            raise RuntimeError(f"HDHive 无法建立会话：{blocked}。")
        raise RuntimeError(
            "HDHive 无法建立会话：未获取到 token（登录失败或站点动作ID已更新）。"
            "建议：确认 HDHIVE_ACCOUNTS 账号密码有效；如仍失败请在后台配置 HDHIVE_LOGIN_ACTION_ID_OVERRIDE，"
            "并查看日志中的状态码/cookie_keys 以定位登录失败原因。"
        )
    try:
        yield c
    finally:
        try:
            c.close()
        except Exception as e:
            biz.warn_once(
                "⚠️ 关闭 HDHive 会话失败：已忽略（不影响本次请求），但可能导致连接未及时释放。建议：如频繁出现请检查 httpx 客户端关闭逻辑。",
                key="hdhive:client_close_failed",
                exc_info=(type(e), e, e.__traceback__),
            )


def _looks_like_server_action_not_found(resp: httpx.Response | None) -> bool:
    if resp is None:
        return False
    if int(getattr(resp, "status_code", 0) or 0) != 404:
        return False
    head = (resp.text or "")[:200]
    return "Server action not found" in head


def _probe_route_status(referer_path: str) -> tuple[int | None, str]:
    """Best-effort GET to determine whether route exists.

    Returns (status_code, final_url_str).
    Never raises.
    """

    url = f"{HDHIVE_BASE_URL}{referer_path}"
    try:
        with _get_session_or_raise() as c:
            r = c.get(url, headers={"Accept": "text/html,application/xhtml+xml"})
            return int(r.status_code), str(r.url)
    except Exception:
        return None, url


def _parse_flight_line1(resp_text: str) -> Any:
    """Parse Next.js Flight response and return the JSON object on line '1:' if present."""

    for line in (resp_text or "").strip().split("\n"):
        line = line.strip()
        if not line:
            continue
        if line.startswith("1:"):
            raw = line[2:].strip()
            # If it's a JSON string, decode it.
            if raw.startswith('"') and raw.endswith('"'):
                try:
                    return json.loads(raw)
                except Exception:
                    return raw
            # Try JSON object/array
            if (raw.startswith("{") and raw.endswith("}")) or (raw.startswith("[") and raw.endswith("]")):
                try:
                    return json.loads(raw)
                except Exception:
                    return raw
            return raw
    return ""


def _call_server_action(*, action_id: str, payload_arg: Any, referer_path: str, unclear_is_error: bool = False) -> Any:
    """Call a Next.js Server Action bound to referer_path.

    payload_arg is a single argument (will be wrapped as JSON array).

    unclear_is_error：会扣积分的动作（解锁）用。请求发出后读超时、对方断开、5xx、返回空结果时，
    动作可能已经执行，抛 HDHiveActionResultUnclear，调用方不能再重发。
    """

    url = f"{HDHIVE_BASE_URL}{referer_path}"
    tree = build_router_state_tree_for_path(referer_path)

    headers = {
        "Accept": "text/x-component",
        "Next-Action": action_id,
        "Content-Type": "text/plain;charset=UTF-8",
        "Origin": HDHIVE_BASE_URL,
        "Referer": url,
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
        "Accept-Language": "zh-CN,zh-Hans;q=0.9",
    }
    if tree:
        headers["Next-Router-State-Tree"] = tree

    with _get_session_or_raise() as c:
        # 预热 GET：一些部署会依赖 csrf/session cookie。
        try:
            c.get(url, headers={"Accept": "text/html"})
        except Exception as e:
            biz.warn(
                "⚠️ HDHive 动作调用预热失败：无法 GET 资源页获取 cookie，将继续尝试调用（可能失败）。建议：检查网络/代理/站点可达性。",
                路由=referer_path,
                动作ID前缀=str(action_id)[:10] + "…",
                exc_info=(type(e), e, e.__traceback__),
            )

        try:
            resp = c.post(url, headers=headers, content=json.dumps([payload_arg], separators=(",", ":"), ensure_ascii=False))
        except httpx.HTTPError as exc:
            if unclear_is_error and request_maybe_sent(exc):
                raise HDHiveActionResultUnclear(f"请求发出后出错：{type(exc).__name__}") from exc
            raise

    if unclear_is_error and resp.status_code >= 500:
        raise HDHiveActionResultUnclear(f"服务端返回 HTTP {resp.status_code}")
    resp.raise_for_status()
    result = _parse_flight_line1(resp.text)
    if unclear_is_error and result in (None, ""):
        raise HDHiveActionResultUnclear("返回空结果")
    return result


def _call_with_retry(
    *,
    action_name: str,
    referer_path: str,
    payload_arg: Any,
    get_action_id: Callable[[bool], str],
    invalidate_action_id_cache: Callable[[], None],
    unclear_is_error: bool = False,
) -> Any:
    """Call a server action with self-healing retry.

    Retries:
      - 401/403: clear token -> relogin -> retry once
      - 404 (Server action not found / route exists): refresh actionId -> retry once
      - empty Flight result: refresh actionId, then relogin as last resort

    unclear_is_error=True 时（解锁）只保留 401/403/404 这两种重发：请求被拒、动作没执行。
    空结果、读超时、5xx 直接抛 HDHiveActionResultUnclear，不再重发。
    """

    action_id = get_action_id(False)

    def _call(aid: str) -> Any:
        return _call_server_action(action_id=aid, payload_arg=payload_arg, referer_path=referer_path, unclear_is_error=unclear_is_error)

    try:
        result = _call(action_id)
        if result not in (None, ""):
            return result
    except httpx.HTTPStatusError as e:
        status = e.response.status_code if e.response is not None else None

        if status in (401, 403):
            biz.info(
                "ℹ️ HDHive 会话已过期：检测到未授权状态码，将自动重新登录后重试。无需操作。",
                动作=action_name,
                状态码=status,
            )
            clear_token()
            get_token(force_refresh=True)
            action_id2 = get_action_id(False)
            return _call(action_id2)

        if status == 404:
            # Distinguish: route missing vs actionId changed.
            route_status, final_url = _probe_route_status(referer_path)

            if route_status == 404:
                biz.warn(
                    "⚠️ HDHive 资源路由不存在：POST 动作返回 404，且 GET 资源页也为 404。"
                    "将把异常上抛给上层用于路由回退。建议：确认资源路由/slug 是否有效，或更新路由回退策略。",
                    动作=action_name,
                    路由=referer_path,
                    动作ID前缀=str(action_id)[:10] + "…",
                    GET状态码=route_status,
                    地址=final_url,
                )
                raise

            if _looks_like_server_action_not_found(e.response) or (route_status and route_status < 400):
                biz.warn(
                    "⚠️ HDHive 动作ID疑似已更新：资源页可访问，但 Server Action 调用返回 404。将自动刷新动作ID后重试。",
                    动作=action_name,
                    路由=referer_path,
                    动作ID前缀=str(action_id)[:10] + "…",
                    GET状态码=route_status,
                    地址=final_url,
                    响应片段=(e.response.text or "")[:160] if e.response is not None else "",
                )
                try:
                    invalidate_action_id_cache()
                except Exception:
                    biz.warn_once(
                        "⚠️ 清理动作ID缓存失败：将继续尝试重新识别（可能失败）。建议：检查 KV 存储/权限。",
                        key=f"hdhive:{action_name}:invalidate_cache_failed",
                        exc_info=True,
                    )
                action_id2 = get_action_id(True)
                return _call(action_id2)

        # Other status codes: do not swallow.
        biz.fail(
            "❌ HDHive 动作调用失败：服务端返回 HTTP 错误状态码。建议：检查站点可达性/登录态；如近期站点更新请开启动作ID识别或使用 override。",
            动作=action_name,
            路由=referer_path,
            状态码=status,
            动作ID前缀=str(action_id)[:10] + "…",
            exc=e,
        )
        raise

    # Empty or None result: try refresh actionId first.
    biz.warn(
        "⚠️ HDHive 动作返回空结果：可能是动作ID/请求指纹已变化，将先刷新动作ID后重试。",
        动作=action_name,
        路由=referer_path,
        动作ID前缀=str(action_id)[:10] + "…",
    )

    try:
        invalidate_action_id_cache()
        action_id2 = get_action_id(True)
        result2 = _call_server_action(action_id=action_id2, payload_arg=payload_arg, referer_path=referer_path)
        if result2 not in (None, ""):
            return result2
    except Exception as e2:
        biz.warn(
            "⚠️ 刷新动作ID后仍失败：将自动重新登录后再试一次。建议：如持续失败请检查账号/网络或使用 override。",
            动作=action_name,
            路由=referer_path,
            exc_info=(type(e2), e2, e2.__traceback__),
        )

    clear_token()
    get_token(force_refresh=True)
    action_id3 = get_action_id(False)
    return _call_server_action(action_id=action_id3, payload_arg=payload_arg, referer_path=referer_path)


# ---------------------------------------------------------------------------
# Legacy encrypt/decrypt wrappers
# ---------------------------------------------------------------------------


def encrypt_params(params: dict, referer_path: str) -> str:
    params["utctimestamp"] = int(time.time())
    payload_str = json.dumps(params, separators=(",", ":"), ensure_ascii=False)

    def _get(force: bool) -> str:
        return get_encrypt_action_id(referer_path=referer_path, force_refresh=force)

    def _inv() -> None:
        invalidate_cipher_action_id_cache(kind="encrypt", referer_path=referer_path)

    result = _call_with_retry(
        action_name="encrypt",
        referer_path=referer_path,
        payload_arg=payload_str,
        get_action_id=_get,
        invalidate_action_id_cache=_inv,
    )

    # encrypt action returns a string
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False)


def decrypt_data(encrypted: str, referer_path: str) -> dict:
    def _get(force: bool) -> str:
        return get_decrypt_action_id(referer_path=referer_path, force_refresh=force)

    def _inv() -> None:
        invalidate_cipher_action_id_cache(kind="decrypt", referer_path=referer_path)

    result = _call_with_retry(
        action_name="decrypt",
        referer_path=referer_path,
        payload_arg=encrypted,
        get_action_id=_get,
        invalidate_action_id_cache=_inv,
    )

    if isinstance(result, dict):
        return result
    if isinstance(result, str):
        try:
            return json.loads(result)
        except json.JSONDecodeError:
            return {"raw": result}
    return {"raw": str(result)}


# ---------------------------------------------------------------------------
# Resource unlock action (newer flow)
# ---------------------------------------------------------------------------


def unlock_resource_v2(*, slug: str, referer_path: str) -> dict:
    """Unlock a resource via the resource page Server Action.

    Returns dict payload (decoded from Flight line 1) on success.
    Raises on HTTP errors.

    Note: actionId is resolved via unlock_action.py (override+discovery+cache).
    """

    def _get(force: bool) -> str:
        return get_resource_unlock_action_id(referer_path=referer_path, slug=slug, force_refresh=force)

    def _inv() -> None:
        invalidate_resource_unlock_action_id_cache(referer_path)

    aid = _get(False)
    if not aid:
        raise RuntimeError(
            "未获得资源解锁动作ID：自动识别失败或被禁用。建议：启用 HDHIVE_RESOURCE_UNLOCK_DISCOVERY_ENABLED 或设置 HDHIVE_RESOURCE_UNLOCK_ACTION_ID_OVERRIDE。"
        )

    # 解锁会扣积分：发出去以后结果说不准就不再重发，交给上层用不扣分的接口查链接
    result = _call_with_retry(
        action_name="unlock",
        referer_path=referer_path,
        payload_arg=slug,
        get_action_id=_get,
        invalidate_action_id_cache=_inv,
        unclear_is_error=True,
    )

    if isinstance(result, dict):
        return result
    if isinstance(result, str):
        try:
            return json.loads(result)
        except Exception:
            return {"raw": result}
    return {"raw": str(result)}


def get_resource_url_v2(*, slug: str, referer_path: str) -> dict:
    """Get a resource URL via the resource page Server Action (non-unlock preferred).

    Returns dict payload (decoded from Flight line 1) on success.
    Raises on HTTP errors or when actionId is not available.

    Note: actionId is resolved via resource_url_action.py (override+discovery+cache).
    """

    def _get(force: bool) -> str:
        return get_resource_url_action_id(referer_path=referer_path, slug=slug, force_refresh=force)

    def _inv() -> None:
        invalidate_resource_url_action_id_cache(referer_path)

    aid = _get(False)
    if not aid:
        raise RuntimeError(
            "未获得资源链接动作ID：自动识别失败或被禁用。建议：启用 HDHIVE_RESOURCE_URL_DISCOVERY_ENABLED 或设置 HDHIVE_RESOURCE_URL_ACTION_ID_OVERRIDE。"
        )

    result = _call_with_retry(
        action_name="get_url",
        referer_path=referer_path,
        payload_arg=slug,
        get_action_id=_get,
        invalidate_action_id_cache=_inv,
    )

    if isinstance(result, dict):
        return result
    if isinstance(result, str):
        try:
            return json.loads(result)
        except Exception:
            return {"raw": result}
    return {"raw": str(result)}


def fetch_page(url: str) -> httpx.Response:
    """GET a HDHive page with auth, retry on 401/403.

    登录 Cookie 没有限定域名，带去哪个网站就发给哪个网站：只请求 HDHive 自己的地址，旧域名换成现在的。
    """

    target = canonical_hdhive_url(url)
    if target is None:
        # 只报域名：消息里的链接可能带着账号密码
        raise ValueError(f"不是 HDHive 的地址（{urlsplit(str(url or '')).hostname or '无法解析'}），不带登录信息去请求")
    url = target
    with _get_session_or_raise() as c:
        resp = c.get(url)

    # 检查是否被重定向到登录页
    if "/login" in str(resp.url) or (resp.status_code in (401, 403)):
        biz.info("ℹ️ HDHive 需要登录：页面提示未认证，将自动重新登录后重试。无需操作。")
        clear_token()
        get_token(force_refresh=True)
        with _get_session_or_raise() as c2:
            resp = c2.get(url)

    resp.raise_for_status()
    return resp
