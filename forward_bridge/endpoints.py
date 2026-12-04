from __future__ import annotations

import time
from typing import Any, Dict, Optional

import httpx

from core.http import async_request_with_retry_json
from core.logging import get_biz_logger
from core.metrics import metrics

from .auth import mediahelp_headers, relogin_mediahelp, warn_relogin_not_done
from .auth_state import get_mediahelp_state, mh_abs_url
from .client import get_client, mh_request
from .config import log
from .http_utils import safe_json, short_text
from .mediahelp_instance import mediahelp_target
from .notifications import notify_mediahelp
from .notify_ctx import get_login_notify_ctx
from .subscription_identity import SubscriptionStateUnavailable

biz = get_biz_logger(__name__)


def build_subscription_execute_url(uuid: str) -> str:
    # 延迟导入，避免 endpoints -> mh_api -> http_client -> endpoints 的循环导入打结。
    from .mh_api import build_subscription_execute_url as _build_subscription_execute_url

    return _build_subscription_execute_url(uuid)


def _mediahelp_http_settings(timeout: float) -> tuple[int, float, float, float]:
    try:
        from settings.runtime import get_settings

        settings = get_settings()
        max_attempts = int(getattr(settings, "MEDIAHELP_HTTP_MAX_ATTEMPTS", 3) or 3)
        timeout = float(getattr(settings, "MEDIAHELP_HTTP_TIMEOUT_SEC", timeout) or timeout)
        bo_first = float(getattr(settings, "MEDIAHELP_HTTP_BACKOFF_FIRST_SEC", 0.0) or 0.0)
        bo_base = float(getattr(settings, "MEDIAHELP_HTTP_BACKOFF_BASE_SEC", 1.0) or 1.0)
        return max_attempts, timeout, bo_first, bo_base
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail("MediaHelp HTTP 配置解析失败（使用默认值）", 原因=type(e).__name__)
        return 3, timeout, 0.0, 1.0


def _observe_mediahelp_request(status: int, dur_ms: int) -> None:
    try:
        metrics.observe("external_request_ms", dur_ms, labels={"service": "mediahelp"})
        if 200 <= int(status) < 400:
            metrics.inc("external_success_total", labels={"service": "mediahelp"})
        else:
            metrics.inc("external_error_total", labels={"service": "mediahelp", "status": str(int(status))})
    except (ValueError, TypeError, AttributeError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：指标记录失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            status=status,
            原因=type(e).__name__,
        )


async def _do_mediahelp_json_request(
    client: Any,
    *,
    method: str,
    url: str,
    headers: Dict[str, str],
    params: Any,
    json_body: Any,
    data: Any,
    files: Any,
    timeout: float,
    max_attempts: int,
    backoff: tuple[float, float],
    ctx: str,
    text_snip_len: int,
    quiet: bool = False,
) -> tuple[int, Any, str, int]:
    t0 = time.perf_counter()
    status, data_obj, text_snip = await async_request_with_retry_json(
        client,
        method,
        url,
        params=params,
        json=json_body,
        data=data,
        files=files,
        headers=headers,
        timeout=timeout,
        max_attempts=max_attempts,
        backoff=backoff,
        log_ctx=f"mediahelp:{ctx or url}",
        text_snip_len=text_snip_len,
        quiet=quiet,
    )
    dur_ms = int((time.perf_counter() - t0) * 1000)
    _observe_mediahelp_request(int(status), dur_ms)
    return int(status), data_obj, text_snip, dur_ms


async def _notify_mediahelp_best_effort(event: str, payload: dict[str, Any], *, log_event: str) -> None:
    try:
        await notify_mediahelp(event, payload)
    except (RuntimeError, ValueError, TypeError, httpx.HTTPError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：MediaHelp 通知发送失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            event=log_event,
            原因=type(e).__name__,
        )


def _can_retry_mediahelp_401(*, status: int, retry_on_401: bool, with_auth: bool) -> bool:
    state = get_mediahelp_state()
    return bool(status == 401 and retry_on_401 and with_auth and state.login_username and state.login_password)


async def _retry_mediahelp_json_after_401(
    *,
    status: int,
    data_obj: Any,
    text_snip: str,
    retry_on_401: bool,
    with_auth: bool,
    original_headers: dict[str, str],
    request_once: Any,
) -> tuple[int, Any, str]:
    if not _can_retry_mediahelp_401(status=status, retry_on_401=retry_on_401, with_auth=with_auth):
        return status, data_obj, text_snip

    log("⚠️ MediaHelp 返回 401，尝试自动重新登录并重试一次")
    await _notify_mediahelp_best_effort(
        "mediahelp_not_authenticated",
        {"detail": "HTTP 401 / Not authenticated", **get_login_notify_ctx()},
        log_event="not_authenticated",
    )
    state = get_mediahelp_state()
    # 连不上 MediaHelp 时 relogin_mediahelp 抛出，和原请求连不上一样交给调用方
    outcome = await relogin_mediahelp(state.login_username, state.login_password)  # type: ignore[arg-type]
    if not outcome.ok and not outcome.counts_as_login_failure:
        warn_relogin_not_done(outcome)
        return status, data_obj, text_snip
    if not outcome.ok:
        log("❌ 重新登录 MediaHelp 失败，放弃重试")
        await _notify_mediahelp_best_effort(
            "mediahelp_login_failed",
            {
                "username": (get_mediahelp_state().login_username or ""),
                "status_code": 401,
                "reason": "HTTP 401 / Not authenticated",
                **get_login_notify_ctx(),
            },
            log_event="login_failed",
        )
        return status, data_obj, text_snip

    await _notify_mediahelp_best_effort(
        "mediahelp_login_success",
        {"username": state.login_username or "", **get_login_notify_ctx()},
        log_event="login_success",
    )
    retry_headers = mediahelp_headers(with_auth=True)
    retry_headers.update(original_headers)
    status, data_obj, text_snip, _dur_ms = await request_once(retry_headers)
    return status, data_obj, text_snip


async def mh_request_json(
    method: str,
    url: str,
    *,
    ctx: str = "",
    default: Any = None,
    with_auth: bool = True,
    retry_on_401: bool = True,
    timeout: float = 15.0,
    text_snip_len: int = 600,
    quiet: bool = False,
    **kwargs: Any,
) -> tuple[int, Any, Optional[str], str]:
    """Leak-proof MediaHelp JSON request with unified retry/timeout/metrics.

    Returns: (status_code, data, err, text_snip)

    - Uses core.http_retry.async_request_with_retry_json() for retries.
    - Always closes the response (handled by the retry wrapper).
    - Optional single 401 re-login retry when with_auth=True.
    - quiet=True keeps the same retries and metrics but logs retries/failures at detail
      level only; for callers that report the outcome themselves (dashboard health probe).
    """
    headers = kwargs.pop("headers", {}) or {}
    base_headers = mediahelp_headers(with_auth=with_auth)
    base_headers.update(headers)

    client = await get_client()
    max_attempts, timeout, bo_first, bo_base = _mediahelp_http_settings(timeout)

    url = mh_abs_url(url)
    if not (url.startswith("http://") or url.startswith("https://")):
        raise httpx.InvalidURL(f"MediaHelp base URL not configured or invalid: {url!r}")

    # Map common request kwargs for retry helper.
    params = kwargs.pop("params", None)
    json_body = kwargs.pop("json", None)
    data = kwargs.pop("data", None)
    files = kwargs.pop("files", None)

    async def _do_request(hdrs: Dict[str, str]) -> tuple[int, Any, str, int]:
        return await _do_mediahelp_json_request(
            client,
            method=method,
            url=url,
            params=params,
            json_body=json_body,
            data=data,
            files=files,
            headers=hdrs,
            timeout=timeout,
            max_attempts=max_attempts,
            backoff=(bo_first, bo_base),
            ctx=ctx,
            text_snip_len=text_snip_len,
            quiet=quiet,
        )

    status, data_obj, text_snip, _ = await _do_request(base_headers)
    status, data_obj, text_snip = await _retry_mediahelp_json_after_401(
        status=status,
        data_obj=data_obj,
        text_snip=text_snip,
        retry_on_401=retry_on_401,
        with_auth=with_auth,
        original_headers=headers,
        request_once=_do_request,
    )

    # Normalize return fields
    if data_obj is None:
        data_obj = default
    err: Optional[str] = None
    if status >= 400:
        err = f"HTTP {status}"
    return status, data_obj, err, str(text_snip or "")


async def mh_request_text(
    method: str,
    url: str,
    *,
    with_auth: bool = True,
    retry_on_401: bool = True,
    timeout: float = 15.0,
    text_snip_len: int = 600,
    **kwargs: Any,
) -> tuple[int, str, str]:
    """Leak-proof MediaHelp text request.

    Returns: (status_code, text, text_snip)
    """
    resp: httpx.Response | None = None
    try:
        # Defensive: allow callers to pass these via **kwargs without causing duplicate-kw TypeError.
        kwargs.pop("with_auth", None)
        kwargs.pop("retry_on_401", None)
        kwargs.pop("timeout", None)
        resp = await mh_request(
            method,
            url,
            with_auth=with_auth,
            retry_on_401=retry_on_401,
            timeout=timeout,
            **kwargs,
        )
        txt = ""
        try:
            txt = resp.text or ""
        except (ValueError, TypeError, AttributeError, UnicodeDecodeError) as e:
            biz.detail("响应文本读取失败（返回空字符串）", 原因=type(e).__name__)
            txt = ""
        snip = short_text(txt, limit=int(text_snip_len or 0) or 600) if text_snip_len else ""
        return int(getattr(resp, "status_code", 0) or 0), txt, snip
    finally:
        if resp is not None:
            try:
                await resp.aclose()
            except (OSError, IOError, RuntimeError, httpx.HTTPError) as e:
                biz.warn_once(
                    "⚠️ 非关键异常已忽略：响应关闭失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 原因=type(e).__name__
                )


async def mh_execute_subscription(uuid: str) -> tuple[bool, str]:
    """触发 MediaHelp 的订阅执行。"""
    try:
        with mediahelp_target():
            return await _mh_execute_subscription(uuid)
    except SubscriptionStateUnavailable as exc:
        return False, str(exc)


async def _mh_execute_subscription(uuid: str) -> tuple[bool, str]:
    url = build_subscription_execute_url(uuid)
    resp: httpx.Response | None = None
    try:
        resp = await mh_request("POST", url, timeout=30)
        if resp is None:
            return False, "mh_request_returned_none"

        text_snip = ""
        try:
            text_snip = (resp.text or "")[:600]
        except (ValueError, TypeError, AttributeError, UnicodeDecodeError) as e:
            biz.detail("响应文本片段读取失败（返回空字符串）", 原因=type(e).__name__)
            text_snip = ""

        if resp.status_code != 200:
            return False, text_snip

        data, err = safe_json(resp, ctx="subscription/execute", default={})
        if err:
            return False, text_snip

        code = data.get("code")
        message = str(data.get("message") or "")
        if code in (0, 200, None):
            return True, message or "ok"
        return False, message or text_snip
    finally:
        if resp is not None:
            try:
                await resp.aclose()
            except (OSError, IOError, RuntimeError, httpx.HTTPError) as e:
                biz.warn_once(
                    "⚠️ 非关键异常已忽略：响应关闭失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 原因=type(e).__name__
                )
