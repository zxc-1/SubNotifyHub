from __future__ import annotations

import asyncio
from typing import Any, Dict

import httpx

from core.http import get_http_client
from core.logging.admin_ops import log_ok, log_run, logger
from core.logging.logctx import get_trace_id
from forward_bridge.auth import classify_login_status, not_a_login_failure_hint, parse_retry_after_seconds
from forward_bridge.config import get_mediahelp_base
from forward_bridge.http_client import have_token, mh_request_json, set_mediahelp_token
from forward_bridge.notifications import notify_mediahelp
from ports.settings_provider import get_settings, reload_settings


def _payload_dict(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    return payload if isinstance(payload, dict) else {}


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _payload_text(body: Dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = _clean_text(body.get(key))
        if value:
            return value
    return ""


def _looks_like_masked_secret(value: Any) -> bool:
    text = _clean_text(value)
    return bool(text) and (set(text) == {"*"} or "****" in text)


_NOT_A_LOGIN_FAILURE_CODES = {
    "unreachable": "MEDIAHELP_UNREACHABLE",
    "rate_limited": "MEDIAHELP_RATE_LIMITED",
    "unexpected_response": "MEDIAHELP_UNEXPECTED_RESPONSE",
    "store_failed": "MEDIAHELP_TOKEN_STORE_FAILED",
}


def _not_a_login_failure_result(failure: str, reason: str, *, stage: str, retry_after_sec: int | None = None) -> Dict[str, Any]:
    """不是 MediaHelp 明确拒绝（连不上、限流、响应不是预期的登录结果、本地写 token 失败）：不是账号密码的问题，不发「登录失败」通知。"""
    what, advice = not_a_login_failure_hint(failure, retry_after_sec=retry_after_sec)
    logger.warn(
        "⚠️ MediaHelp %s未完成：%s（%s），不是账号密码的问题，不算登录失败，也不发登录失败通知。建议：%s。",
        stage,
        what,
        reason,
        advice,
        原因=reason,
        trace_id=get_trace_id(),
    )
    return {"ok": False, "code": _NOT_A_LOGIN_FAILURE_CODES[failure], "detail": f"{what}（{reason}），这次不算登录失败。建议：{advice}。"}


def _resolve_mediahelp_base(body: Dict[str, Any]) -> str:
    base = _payload_text(body, "base", "mediahelp_base", "url")
    if not base:
        base = get_mediahelp_base()
    return base.rstrip("/")


def _resolve_login_fields(body: Dict[str, Any]) -> tuple[str, str]:
    settings = get_settings()
    username = _payload_text(body, "username", "mediahelp_username")
    if not username:
        username = _clean_text(getattr(settings, "MEDIAHELP_LOGIN_USERNAME", ""))

    password = _payload_text(body, "password", "mediahelp_password")
    if _looks_like_masked_secret(password):
        password = ""
    if not password:
        password = _clean_text(getattr(settings, "MEDIAHELP_LOGIN_PASSWORD", ""))
    return username, password


async def login(payload: Dict[str, Any] | None) -> Dict[str, Any]:  # noqa: C901  # modularity: ignore
    """Login MediaHelp and persist MEDIAHELP_TOKEN."""
    body = _payload_dict(payload)
    base = _resolve_mediahelp_base(body)
    if not base:
        logger.warn("⚠️ MediaHelp 登录已拒绝：未配置 MEDIAHELP_BASE，无法访问 MediaHelp 服务。建议在设置中配置 MEDIAHELP_BASE 后重试。", trace_id=get_trace_id())
        return {"ok": False, "detail": "MEDIAHELP_BASE missing"}

    username, password = _resolve_login_fields(body)
    if not username or not password:
        logger.warn("⚠️ MediaHelp 登录已拒绝：缺少用户名或密码。建议在登录表单填写完整信息后重试。", trace_id=get_trace_id())
        return {"ok": False, "detail": "username/password missing"}

    url = f"{base}/api/v1/auth/login"
    log_run(logger, "▶️ MediaHelp 登录：开始请求 token 并尝试写入运行时/配置。失败将返回错误提示给前端。", step="admin_mediahelp_login", phase="start")
    try:
        client = await get_http_client()
        resp = await client.post(url, json={"username": username, "password": password})
        try:
            failure = classify_login_status(resp.status_code)
            if failure is not None and failure != "rejected":
                retry_after_sec = parse_retry_after_seconds(resp.headers) if failure == "rate_limited" else None
                return _not_a_login_failure_result(failure, f"HTTP {resp.status_code}", stage="登录", retry_after_sec=retry_after_sec)
            if failure == "rejected":
                try:
                    await notify_mediahelp(
                        "mediahelp_login_failed",
                        {
                            "username": username,
                            "status_code": int(resp.status_code),
                            "reason": f"http_{int(resp.status_code)}",
                            "login_via": "webui",
                            "source_tag": "Web UI",
                        },
                    )
                except Exception:
                    logger.warn_once(
                        "⚠️ 非关键异常已忽略：发送 MediaHelp 登录失败通知失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    )
                return {"ok": False, "detail": f"http_{resp.status_code}", "code": "MEDIAHELP_LOGIN_FAILED"}

            try:
                data = resp.json() or {}
            except ValueError:
                return _not_a_login_failure_result("unexpected_response", "响应不是 JSON", stage="登录")
            token = ((data.get("data") or {}) if isinstance(data, dict) else {}).get("access_token")
            if not token:
                try:
                    await notify_mediahelp(
                        "mediahelp_login_failed",
                        {
                            "username": username,
                            "status_code": 200,
                            "reason": "no_access_token",
                            "login_via": "webui",
                            "source_tag": "Web UI",
                        },
                    )
                except Exception:
                    logger.warn_once(
                        "⚠️ 非关键异常已忽略：发送 MediaHelp 登录失败通知失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    )
                return {"ok": False, "detail": "no_access_token", "code": "MEDIAHELP_LOGIN_FAILED"}
        finally:
            try:
                await resp.aclose()
            except (RuntimeError, OSError):
                logger.warn_once("⚠️ 非关键异常已忽略：关闭 HTTP 响应失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")
    except (httpx.RequestError, TimeoutError) as e:
        return _not_a_login_failure_result("unreachable", type(e).__name__, stage="登录")
    except Exception as e:
        # 不是 MediaHelp 明确拒绝，不发「登录失败」通知；原因写进日志（带堆栈）和返回值
        logger.fail(
            "❌ MediaHelp 登录没完成：请求 MediaHelp 登录接口时发生意外异常，不算登录失败。建议按日志里的堆栈排查。", exc_info=True, trace_id=get_trace_id()
        )
        return {"ok": False, "detail": str(e)}

    # update runtime token：没写进去就不算登录成功（不写 .env、不发通知），也不是账号密码的问题
    try:
        token_stored = await asyncio.to_thread(set_mediahelp_token, str(token), persist=True, source="admin")
    except (OSError, RuntimeError) as e:
        return _not_a_login_failure_result("store_failed", type(e).__name__, stage="登录")
    if not token_stored:
        return _not_a_login_failure_result("store_failed", "token_store_failed", stage="登录")

    # persist to .env (atomic)
    try:
        from core.storage import update_env_file

        ok = await asyncio.to_thread(update_env_file, {"MEDIAHELP_TOKEN": str(token)})
        if ok:
            await asyncio.to_thread(reload_settings)
    except (OSError, RuntimeError, ValueError) as e:
        logger.warn(
            "⚠️ 持久化 MEDIAHELP_TOKEN 失败：已登录但无法写入 .env（重启后可能失效）。建议检查 ENV 挂载路径与写权限。",
            原因=type(e).__name__,
            trace_id=get_trace_id(),
        )

    log_ok(logger, "✅ MediaHelp 登录成功：token 已写入运行时并已尝试持久化。无需操作。")

    try:
        await notify_mediahelp(
            "mediahelp_login_success",
            {"username": username, "login_via": "webui", "source_tag": "Web UI"},
        )
    except Exception:
        logger.warn_once("⚠️ 非关键异常已忽略：发送 MediaHelp 登录成功通知失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")
    return {"ok": True}


async def test(payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
    body = _payload_dict(payload)
    base = _resolve_mediahelp_base(body)
    if not base:
        logger.warn("⚠️ MediaHelp 连通性测试已拒绝：未配置 MEDIAHELP_BASE。建议先配置后重试。", trace_id=get_trace_id())
        return {"ok": False, "detail": "MEDIAHELP_BASE missing"}
    if not have_token() and not str(getattr(get_settings(), "MEDIAHELP_TOKEN", "") or "").strip():
        username, password = _resolve_login_fields(body)
        if not username or not password:
            logger.warn("⚠️ MediaHelp 连通性测试已拒绝：未配置 MEDIAHELP_TOKEN。建议先登录或配置 token 后重试。", trace_id=get_trace_id())
            return {"ok": False, "detail": "MEDIAHELP_TOKEN missing"}
        login_result = await login(payload)
        if not bool(login_result.get("ok")):
            return login_result

    try:
        url = f"{base}/api/v1/subscription/list"
        status_code, _data, _err, _snip = await mh_request_json(
            "GET",
            url,
            ctx="admin:mediahelp_test",
            params={"page": 1, "page_size": 1},
            timeout=15,
        )
        if status_code >= 500:
            return _not_a_login_failure_result("unreachable", f"HTTP {status_code}", stage="连通性测试")
        if status_code != 200:
            return {"ok": False, "detail": f"http_{status_code}"}
        return {"ok": True}
    except (httpx.RequestError, TimeoutError) as e:
        return _not_a_login_failure_result("unreachable", type(e).__name__, stage="连通性测试")
    except Exception as e:
        logger.fail("❌ MediaHelp 连通性测试失败：请求订阅列表接口时发生异常。建议检查网络/Token 是否有效。", exc_info=True, trace_id=get_trace_id())
        return {"ok": False, "detail": str(e)}
