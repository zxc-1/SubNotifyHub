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


# 配置页「测试 MediaHelp」按 code 选状态和颜色，detail 原样显示给人看：每种没成都要有 code，detail 写成一句话。
_MISSING_SETTINGS = {
    "base": ("没填 MediaHelp 地址（MEDIAHELP_BASE）", "在「上游 MediaHelp」里填好地址再测试"),
    "account": ("没有可用的 MediaHelp 用户名和密码", "在「上游 MediaHelp」里填好用户名和密码再测试"),
    "token": ("还没有上游 Token，也没有可用来登录的用户名和密码", "在「上游 MediaHelp」里填好用户名和密码再测试，测试会先登录拿 Token"),
}


def _not_configured_result(missing: str, *, stage: str) -> Dict[str, Any]:
    what, advice = _MISSING_SETTINGS[missing]
    logger.warn("⚠️ MediaHelp %s没做：%s。建议：%s。", stage, what, advice, 原因=missing, trace_id=get_trace_id())
    return {"ok": False, "code": "MEDIAHELP_NOT_CONFIGURED", "detail": f"{what}。建议：{advice}。"}


def _login_rejected_result(status_code: int) -> Dict[str, Any]:
    detail = f"MediaHelp 拒绝了这组账号密码（HTTP {status_code}）。建议：核对用户名和密码。"
    return {"ok": False, "code": "MEDIAHELP_LOGIN_FAILED", "detail": detail}


def _login_without_token_result() -> Dict[str, Any]:
    detail = "MediaHelp 回了登录结果，但没有返回 Token，多半是账号密码不对。建议：核对用户名和密码，并确认 MEDIAHELP_BASE 指向 MediaHelp 本身。"
    return {"ok": False, "code": "MEDIAHELP_LOGIN_FAILED", "detail": detail}


def _unexpected_error_result(exc: BaseException, *, stage: str) -> Dict[str, Any]:
    text = str(exc).strip()[:200]
    reason = f"{type(exc).__name__}: {text}" if text else type(exc).__name__
    return {"ok": False, "code": "MEDIAHELP_UNEXPECTED_ERROR", "detail": f"MediaHelp {stage}时出了意外错误（{reason}）。建议：按服务日志里的堆栈排查。"}


def _probe_status_result(status_code: int) -> Dict[str, Any]:
    """订阅列表接口不是 200：401/403 是 Token 不被认，429 限流，5xx 连不上，其它多半是地址或版本不对。"""
    if status_code >= 500:
        return _not_a_login_failure_result("unreachable", f"HTTP {status_code}", stage="连通性测试")
    if status_code == 429:
        return _not_a_login_failure_result("rate_limited", f"HTTP {status_code}", stage="连通性测试")
    if status_code in (401, 403):
        # 401 且已保存了账号时 mh_request_json 已经自动重新登录过一次，到这里说明那次也没成或没法登
        advice = "Token 可能已失效；核对「上游 MediaHelp」里的用户名和密码，改过的话保存并重启后再测试（自动重新登录用的是已保存的账号）"
        logger.warn("⚠️ MediaHelp 连通性测试没通过：MediaHelp 不认已保存的 Token（HTTP %s）。建议：%s。", status_code, advice, trace_id=get_trace_id())
        detail = f"MediaHelp 不认已保存的 Token（HTTP {status_code}）。建议：{advice}。"
        return {"ok": False, "code": "MEDIAHELP_TOKEN_REJECTED", "detail": detail}
    advice = "多半是 MEDIAHELP_BASE 地址或 MediaHelp 版本不对，确认地址指向 MediaHelp 本身"
    logger.warn("⚠️ MediaHelp 连通性测试没通过：订阅列表接口回了 HTTP %s。建议：%s。", status_code, advice, trace_id=get_trace_id())
    detail = f"MediaHelp 的订阅列表接口回了意料之外的结果（HTTP {status_code}）。建议：{advice}。"
    return {"ok": False, "code": "MEDIAHELP_UNEXPECTED_RESPONSE", "detail": detail}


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


async def _persist_token_to_env(token: str) -> str:
    """把 token 写进 .env（启动时从这里读）。写进去了返回空串，否则返回原因。

    update_env_file 写失败、校验失败、密钥丢了不让写时都返回 False（原因已记日志）；重新读配置失败不算没写进去。
    """
    from core.storage import update_env_file

    try:
        written = await asyncio.to_thread(update_env_file, {"MEDIAHELP_TOKEN": token})
    except (OSError, RuntimeError, ValueError) as e:
        return type(e).__name__
    if not written:
        return "写入失败，原因见服务日志"
    try:
        await asyncio.to_thread(reload_settings)
    except (OSError, RuntimeError, ValueError) as e:
        logger.warn(
            "⚠️ MEDIAHELP_TOKEN 已写入 .env，但重新读取配置失败：进程内的配置要到重启后才更新，这次登录拿到的 token 照常可用。建议：按日志原因排查配置文件。",
            原因=type(e).__name__,
            trace_id=get_trace_id(),
        )
    return ""


async def login(payload: Dict[str, Any] | None) -> Dict[str, Any]:  # noqa: C901  # modularity: ignore
    """Login MediaHelp and persist MEDIAHELP_TOKEN."""
    body = _payload_dict(payload)
    base = _resolve_mediahelp_base(body)
    if not base:
        return _not_configured_result("base", stage="登录")

    username, password = _resolve_login_fields(body)
    if not username or not password:
        return _not_configured_result("account", stage="登录")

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
                return _login_rejected_result(int(resp.status_code))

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
                return _login_without_token_result()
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
        return _unexpected_error_result(e, stage="登录")

    # update runtime token：没写进去就不算登录成功（不写 .env、不发通知），也不是账号密码的问题
    try:
        token_stored = await asyncio.to_thread(set_mediahelp_token, str(token), persist=True, source="admin")
    except (OSError, RuntimeError) as e:
        return _not_a_login_failure_result("store_failed", type(e).__name__, stage="登录")
    if not token_stored:
        return _not_a_login_failure_result("store_failed", "token_store_failed", stage="登录")

    env_write_failure = await _persist_token_to_env(str(token))
    if env_write_failure:
        # token 已在运行时，这次能用；但启动时读的是 .env，没写进去重启后就没了，所以不报成功
        return _not_a_login_failure_result("store_failed", f"token 没写进 .env：{env_write_failure}；这次能用，重启后要重新登录", stage="登录")

    log_ok(logger, "✅ MediaHelp 登录成功：token 已写入运行时和 .env。无需操作。")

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
        return _not_configured_result("base", stage="连通性测试")
    if not have_token() and not str(getattr(get_settings(), "MEDIAHELP_TOKEN", "") or "").strip():
        username, password = _resolve_login_fields(body)
        if not username or not password:
            return _not_configured_result("token", stage="连通性测试")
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
        if status_code != 200:
            return _probe_status_result(status_code)
        return {"ok": True}
    except (httpx.RequestError, TimeoutError) as e:
        return _not_a_login_failure_result("unreachable", type(e).__name__, stage="连通性测试")
    except Exception as e:
        logger.fail("❌ MediaHelp 连通性测试失败：请求订阅列表接口时发生异常。建议检查网络/Token 是否有效。", exc_info=True, trace_id=get_trace_id())
        return _unexpected_error_result(e, stage="连通性测试")
