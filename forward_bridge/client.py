from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any, Dict

import httpx

from core.http import async_request_with_retry, get_http_client
from core.logging import get_biz_logger
from core.metrics import metrics

from .auth import mediahelp_headers, relogin_mediahelp, warn_relogin_not_done
from .auth_state import get_mediahelp_state, mh_abs_url
from .config import log
from .notifications import notify_mediahelp
from .notify_ctx import get_login_notify_ctx

biz = get_biz_logger(__name__)


async def get_client() -> httpx.AsyncClient:
    return await get_http_client()


async def close_client() -> None:
    """No-op.

    The shared httpx.AsyncClient is managed by core.http_clients and closed by
    the app lifespan hook, not here.
    """
    return None


async def mh_request(
    method: str,
    url: str,
    *,
    with_auth: bool = True,
    retry_on_401: bool = True,
    timeout: float = 15.0,
    **kwargs: Any,
) -> httpx.Response:
    """Unified MediaHelp request (raw Response) with retry/timeout/metrics.

    Prefer mh_request_json() unless you truly need the raw Response.
    NOTE: Caller is responsible for closing the returned Response.
    """
    headers = kwargs.pop("headers", {}) or {}
    base_headers = mediahelp_headers(with_auth=with_auth)
    base_headers.update(headers)

    client = await get_client()

    # Resolve retry/timeout from settings.
    try:
        from settings.runtime import get_settings

        s = get_settings()
        max_attempts = int(getattr(s, "MEDIAHELP_HTTP_MAX_ATTEMPTS", 3) or 3)
        timeout = float(getattr(s, "MEDIAHELP_HTTP_TIMEOUT_SEC", timeout) or timeout)
        bo_first = float(getattr(s, "MEDIAHELP_HTTP_BACKOFF_FIRST_SEC", 0.0) or 0.0)
        bo_base = float(getattr(s, "MEDIAHELP_HTTP_BACKOFF_BASE_SEC", 1.0) or 1.0)
    except (ValueError, TypeError, AttributeError, ImportError, RuntimeError):
        biz.detail("配置读取失败（已使用默认值）", default_retry=3, 超时=timeout)
        max_attempts = 3
        bo_first = 0.0
        bo_base = 1.0

    url = mh_abs_url(url)
    if not (url.startswith("http://") or url.startswith("https://")):
        raise httpx.InvalidURL(f"MediaHelp base URL not configured or invalid: {url!r}")

    params = kwargs.pop("params", None)
    json_body = kwargs.pop("json", None)
    data = kwargs.pop("data", None)
    files = kwargs.pop("files", None)

    async def _do(hdrs: Dict[str, str]) -> httpx.Response:
        t0 = time.perf_counter()
        resp = await async_request_with_retry(
            client,
            method,
            url,
            params=params,
            json=json_body,
            data=data,
            files=files,
            headers=hdrs,
            timeout=timeout,
            max_attempts=max_attempts,
            backoff=(bo_first, bo_base),
            log_ctx=f"mediahelp:{method} {url}",
        )
        dur_ms = int((time.perf_counter() - t0) * 1000)
        try:
            metrics.observe("external_request_ms", dur_ms, labels={"service": "mediahelp"})
            if 200 <= int(resp.status_code) < 400:
                metrics.inc("external_success_total", labels={"service": "mediahelp"})
            else:
                metrics.inc("external_error_total", labels={"service": "mediahelp", "status": str(int(resp.status_code))})
        except (ValueError, TypeError, AttributeError, RuntimeError):
            biz.warn_once(
                "⚠️ 非关键异常已忽略：metrics 记录失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                dur_ms=dur_ms,
                状态码=getattr(resp, "status_code", "?"),
            )
        return resp

    resp = await _do(base_headers)

    if resp.status_code == 401 and retry_on_401 and with_auth and (get_mediahelp_state().login_username) and (get_mediahelp_state().login_password):
        resp = await _relogin_and_retry(resp, headers=headers, request_once=_do)
    return resp


async def _close_stale_response(resp: httpx.Response) -> None:
    try:
        await resp.aclose()
    except (RuntimeError, OSError, httpx.HTTPError):
        biz.warn_once(
            "⚠️ 非关键异常已忽略：响应关闭失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            状态码=getattr(resp, "status_code", "?"),
        )


async def _relogin_and_retry(
    resp: httpx.Response,
    *,
    headers: Dict[str, str],
    request_once: Callable[[Dict[str, str]], Awaitable[httpx.Response]],
) -> httpx.Response:
    """原请求返回 401：重新登录一次再重试。重新登录没成时，把原来那个还没关的响应交回调用方。"""
    log("⚠️ MediaHelp 返回 401，尝试自动重新登录并重试一次")
    try:
        await notify_mediahelp(
            "mediahelp_not_authenticated",
            {"detail": "HTTP 401 / Not authenticated", **get_login_notify_ctx()},
        )
    except (ValueError, TypeError, KeyError, RuntimeError, httpx.HTTPError):
        biz.warn_once("⚠️ 非关键异常已忽略：发送未认证通知失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 状态码=401)
    st = get_mediahelp_state()
    try:
        outcome = await relogin_mediahelp(st.login_username, st.login_password)  # type: ignore[arg-type]
    except (httpx.RequestError, TimeoutError):
        # 连不上 MediaHelp：和原请求连不上一样抛给调用方；它拿不到原来那个 401 响应，这里先关掉
        await _close_stale_response(resp)
        raise
    if not outcome.ok and not outcome.counts_as_login_failure:
        warn_relogin_not_done(outcome)
        return resp
    if not outcome.ok:
        log("❌ 重新登录 MediaHelp 失败，放弃重试")
        try:
            await notify_mediahelp(
                "mediahelp_login_failed",
                {
                    "username": (get_mediahelp_state().login_username or ""),
                    "status_code": 401,
                    "reason": "HTTP 401 / Not authenticated",
                    **get_login_notify_ctx(),
                },
            )
        except (ValueError, TypeError, KeyError, RuntimeError, httpx.HTTPError):
            biz.warn_once(
                "⚠️ 非关键异常已忽略：发送登录失败通知失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                username=get_mediahelp_state().login_username,
            )
        return resp

    # close before retry to avoid pool leak; if relogin fails, the original
    # still-open response goes back to the caller-owned lifecycle (see above).
    await _close_stale_response(resp)
    try:
        await notify_mediahelp(
            "mediahelp_login_success",
            {"username": st.login_username or "", **get_login_notify_ctx()},
        )
    except (ValueError, TypeError, KeyError, RuntimeError, httpx.HTTPError):
        biz.warn_once(
            "⚠️ 非关键异常已忽略：发送登录成功通知失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            username=st.login_username,
        )
    retry_headers = mediahelp_headers(with_auth=True)
    retry_headers.update(headers)
    return await request_once(retry_headers)
