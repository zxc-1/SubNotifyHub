"""HDHive daily check-in (multi-account).

HDHive uses Next.js Server Actions. This module replays the server-action calls
(login + check-in) using httpx.

Design goals:
- Only multi-account is supported via HDHIVE_ACCOUNTS（JSON 数组）.
- 签到参数默认写死为 [false]；UI 不暴露，排障靠日志与高级开关。
- 通过 action discovery + 缓存 + 一次重试，尽量适配站点更新。

Notes:
- We support auto-discovery of check-in actionId (best-effort) to survive
  HDHive deploys. The discovered id is cached in sqlite kv_cache.
- Hard-coded CHECKIN_ACTION_ID is kept as a fallback.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, List

import httpx

from core.cache import kv_cache_delete, kv_cache_get_json, kv_cache_set_json
from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from tg_bot.common.settings_flags import settings_bool

from .action_discovery import discover_checkin_action_id
from .constants import CHECKIN_ACTION_ID, HDHIVE_BASE_URL
from .login_action import build_router_state_tree_for_dashboard

biz = get_biz_logger(__name__)


@dataclass(frozen=True)
class HDHiveAccount:
    username: str
    password: str
    remark: str = ""


class _HDHiveSessionCookies(dict[str, str]):
    def __init__(self, cookies: dict[str, str], *, bind_token: str) -> None:
        super().__init__(cookies)
        self.bind_token = bind_token


def _parse_accounts_from_settings() -> List[HDHiveAccount]:
    """Return accounts list from HDHIVE_ACCOUNTS (multi-account only).

    Rules:
      - HDHIVE_ACCOUNTS must be a JSON array (or a single object).
      - Each item must include username + password.
      - No single-account fallback is provided.

    Any config error will be logged clearly (no silent swallow).
    """

    s = get_settings()
    raw = str(getattr(s, "HDHIVE_ACCOUNTS", "") or "").strip()
    if not raw:
        biz.fail(
            "❌ HDHive 未配置账号：HDHIVE_ACCOUNTS 为空，无法执行签到。"
            "建议：在管理后台「账号管理」新增账号，或设置环境变量 "
            'HDHIVE_ACCOUNTS=[{"username":"u","password":"p"}]。',
            配置项="HDHIVE_ACCOUNTS",
        )
        return []

    try:
        data = json.loads(raw)
    except Exception as e:
        biz.fail(
            "❌ HDHive 多账号解析失败：HDHIVE_ACCOUNTS 不是合法 JSON，无法执行签到。建议：检查是否为 JSON 数组格式。",
            配置项="HDHIVE_ACCOUNTS",
            # 原文含账号密码，只记长度/类型
            长度=len(raw),
            错误类型=type(e).__name__,
            exc=e,
        )
        return []

    if isinstance(data, dict):
        items = [data]
    elif isinstance(data, list):
        items = data
    else:
        biz.fail(
            "❌ HDHive 多账号解析失败：HDHIVE_ACCOUNTS 顶层必须是 JSON 数组"
            "（或对象），无法执行签到。建议：检查环境变量是否为 JSON 数组"
            "（或单对象），并确保引号/转义正确。",
            配置项="HDHIVE_ACCOUNTS",
            实际类型=type(data).__name__,
        )
        return []

    out: List[HDHiveAccount] = []
    for it in items:
        if not isinstance(it, dict):
            biz.warn(
                "⚠️ HDHive 多账号解析：发现非对象条目，已跳过（不影响其他账号）。建议：每个条目必须是 {username,password,remark}。",
                配置项="HDHIVE_ACCOUNTS",
                实际类型=type(it).__name__,
            )
            continue

        u = str(it.get("username") or it.get("user") or "").strip()
        p = str(it.get("password") or it.get("pass") or "").strip()
        remark = str(it.get("remark") or it.get("note") or it.get("nickname") or it.get("name") or "").strip()
        if not u:
            biz.warn(
                "⚠️ HDHive 多账号解析：发现缺少 username 的条目，已跳过。建议：每个账号必须填写用户名。",
                配置项="HDHIVE_ACCOUNTS",
            )
            continue
        if not p:
            biz.warn(
                "⚠️ HDHive 多账号解析：账号缺少 password，已跳过该账号（避免运行时失败）。建议：在后台编辑该账号补充密码后再保存。",
                用户=u,
                配置项="HDHIVE_ACCOUNTS",
            )
            continue
        out.append(HDHiveAccount(username=u, password=p, remark=remark))

    if not out:
        biz.fail(
            "❌ HDHive 未找到可用账号：HDHIVE_ACCOUNTS 中没有任何包含 username+password 的条目，无法执行签到。建议：在管理后台新增账号并保存。",
            配置项="HDHIVE_ACCOUNTS",
        )

    return out


def _parse_checkin_args() -> list[Any]:
    """Parse args list for check-in server-action.

    Your capture shows body is `[false]` (7 bytes), so default is [false].

    If this doesn't match the current HDHive deployment, set
    HDHIVE_CHECKIN_ARGS_JSON to a JSON array, e.g. [false] or [].
    """

    s = get_settings()
    raw = str(getattr(s, "HDHIVE_CHECKIN_ARGS_JSON", "") or "").strip()
    if not raw:
        return [False]
    try:
        v = json.loads(raw)
        if isinstance(v, list):
            return v
        # Allow passing a single value (wrap it)
        return [v]
    except Exception as e:
        biz.warn("⚠️ HDHive 签到参数解析失败：HDHIVE_CHECKIN_ARGS_JSON 不是合法 JSON，将自动使用默认 [false]。建议：检查该环境变量是否为 JSON 数组。", exc=e)
        return [False]


def _parse_flight_payload(resp_text: str) -> dict[str, Any]:
    """解析 Next.js Flight 响应并提取业务 payload。

    Flight 响应通常是多行“编号段”(例如 0:,1:,2:...) 的流式内容。
    旧逻辑只取第一条 1:，在多段场景下可能取错段，从而把“签到成功”误判为“已签到/失败”。

    策略：
      1) 遍历所有编号段，尝试 JSON 反序列化
      2) 优先返回包含 response/error/success 字段的段（更像业务结果）
      3) 实在解析不到时，返回 {'raw': <片段>} 供上层做 mismatch 判断与排查
    """
    import re

    first_obj: dict[str, Any] | None = None
    first_raw: str | None = None

    for line in (resp_text or "").split("\n"):
        line = (line or "").strip()
        if not line:
            continue
        m = re.match(r"^(\d+):(.*)$", line)
        if not m:
            continue
        raw = (m.group(2) or "").strip()
        if first_raw is None:
            first_raw = raw

        try:
            obj = json.loads(raw)
        except Exception:
            continue

        if not isinstance(obj, dict):
            continue

        if first_obj is None:
            first_obj = obj

        if any(k in obj for k in ("response", "error", "success")):
            return obj

    if first_obj is not None:
        return first_obj
    return {"raw": (first_raw or (resp_text or ""))[:500]}


def _looks_like_action_mismatch(resp: httpx.Response, payload: dict[str, Any]) -> bool:
    """Best-effort detection for 'action id changed' situations.

    We avoid requiring a real "failure sample" by using conservative checks:
    - content-type is not text/x-component
    - payload cannot be parsed into expected Flight json
    - payload contains typical Next.js action mismatch hints
    """

    ct = (resp.headers.get("content-type") or "").lower()
    # Not a Flight response (often Cloudflare/HTML challenge or plain error page)
    if "text/x-component" not in ct:
        return True

    if not isinstance(payload, dict):
        return True

    # If parsing failed, we store {'raw': ...}
    if "raw" in payload and "error" not in payload and "success" not in payload:
        raw = str(payload.get("raw") or "")
        low = raw.lower()
        if "action" in low and ("not found" in low or "unknown" in low):
            return True
        if "server action" in low and ("failed" in low or "invariant" in low):
            return True
        return True

    err = payload.get("error")
    if isinstance(err, dict):
        msg = (str(err.get("message") or "") + " " + str(err.get("description") or "")).lower()
        if "action" in msg and ("not found" in msg or "unknown" in msg):
            return True
        if "server action" in msg and ("failed" in msg or "invariant" in msg):
            return True

    return False


def _resolve_checkin_action_id(*, cookies: dict[str, str], force_refresh: bool = False) -> str:
    """Resolve check-in actionId via discovery (best-effort).

    Priority:
      1) HDHIVE_CHECKIN_ACTION_ID_OVERRIDE（手动覆盖）
      2) cached discovered id（本地缓存）
      3) discover now（从站点脚本识别）+ cache

    当 force_refresh=True 时，会忽略本地缓存并强制重新识别（用于重试仍 mismatch 的场景）。
    """

    s = get_settings()

    override = str(getattr(s, "HDHIVE_CHECKIN_ACTION_ID_OVERRIDE", "") or "").strip()
    if override:
        biz.info("ℹ️ HDHive 签到：使用手动指定的动作ID（HDHIVE_CHECKIN_ACTION_ID_OVERRIDE）。", 动作ID=override[:10] + "…")
        return override

    if not settings_bool(getattr(s, "HDHIVE_CHECKIN_DISCOVERY_ENABLED", True), default=True):
        return ""

    try:
        ttl = int(getattr(s, "HDHIVE_CHECKIN_DISCOVERY_TTL_SEC", 30 * 86400) or 30 * 86400)
    except (TypeError, ValueError):
        ttl = 30 * 86400
    ttl = max(3600, min(ttl, 180 * 86400))

    if force_refresh:
        biz.warn(
            "⚠️ HDHive 签到：将强制刷新动作ID（忽略缓存）并重新识别。建议：如频繁出现，可能是站点协议变更/风控页/Cloudflare，需要进一步抓包确认。",
        )
        try:
            kv_cache_delete("hdhive:checkin_action_id:last")
        except Exception as e:
            biz.warn("⚠️ HDHive 签到：清理动作ID缓存失败（不影响本次识别）。建议：检查 KV 存储/权限。", exc=e)
    else:
        cached = kv_cache_get_json("hdhive:checkin_action_id:last")
        if isinstance(cached, dict):
            aid = str(cached.get("action_id") or "").strip()
            if aid:
                biz.detail("使用缓存的签到动作ID。", 动作ID=aid[:10] + "…", 构建ID=str(cached.get("build_id") or "") or None)
                return aid

    res = discover_checkin_action_id(cookies=cookies)
    if res and res.action_id:
        kv_cache_set_json(
            "hdhive:checkin_action_id:last",
            {"action_id": res.action_id, "build_id": res.build_id, "score": res.score, "ts": res.ts},
            ttl_sec=ttl,
        )
        if res.build_id:
            kv_cache_set_json(
                f"hdhive:checkin_action_id:{res.build_id}",
                {"action_id": res.action_id, "score": res.score, "ts": res.ts},
                ttl_sec=ttl,
            )
        biz.ok("✅ HDHive 签到：已识别并缓存最新动作ID。", 动作ID=res.action_id[:10] + "…", 构建ID=res.build_id or None, 置信度=res.score)
        return res.action_id

    biz.warn(
        "⚠️ HDHive 签到：动作ID识别失败（未从页面脚本中提取到 server action）。建议：稍后重试，或临时配置 HDHIVE_CHECKIN_ACTION_ID_OVERRIDE。",
        建议="可稍后重试，或在高级设置中手动填入 HDHIVE_CHECKIN_ACTION_ID_OVERRIDE",
    )
    return ""


def _primary_checkin_action_id() -> str:
    """Primary actionId used for the first check-in attempt.

    优先级：
      1) HDHIVE_CHECKIN_ACTION_ID_OVERRIDE（手动覆盖）
      2) 本地缓存的 discovered actionId（站点更新后识别一次即可稳定）
      3) 内置 CHECKIN_ACTION_ID（兜底）

    说明：这里不主动触发 discovery（避免无谓的网络与噪声日志）。
    """

    s = get_settings()
    override = str(getattr(s, "HDHIVE_CHECKIN_ACTION_ID_OVERRIDE", "") or "").strip()
    if override:
        return override

    cached = kv_cache_get_json("hdhive:checkin_action_id:last")
    if isinstance(cached, dict):
        aid = str(cached.get("action_id") or "").strip()
        if aid:
            biz.detail("使用缓存的签到动作ID作为首选（避免先 404 再识别）。", 动作ID=aid[:10] + "…")
            return aid

    return CHECKIN_ACTION_ID


def _extract_points_from_message(msg: str) -> int | None:
    """Best-effort extract points from messages like "签到成功，获得 8 积分"."""

    raw = str(msg or "")
    try:
        import re

        m = re.search(r"获得\s*(\d+)\s*积\s*分", raw)
        if m:
            return int(m.group(1))
    except Exception:
        return None
    return None


def _normalize_checkin_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize Flight payload into a stable result dict.

    Supported shapes:
      1) {"response": {"success": true, "message": "...", "code": "200"}}
      2) {"success": true, "message": "..."}
      3) {"error": {"success": false, "message": "签到失败", "description": "你已经签到过了...", "code": "400"}}
    """

    # error shape
    err = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(err, dict):
        msg = str(err.get("message") or "")
        desc = str(err.get("description") or "")
        code = str(err.get("code") or "")
        already = ("已" in desc and "签到" in desc) or ("明天" in desc)
        if already:
            pts = _extract_points_from_message(desc) or _extract_points_from_message(msg)
            return {
                "ok": True,
                "kind": "already",
                "message": "already_checked_in",
                "description": desc,
                "code": code,
                "points": pts,
            }
        return {
            "ok": False,
            "kind": "failed",
            "message": msg or "checkin_failed",
            "description": desc,
            "code": code,
        }

    # response shape
    resp2 = payload.get("response") if isinstance(payload, dict) else None
    if isinstance(resp2, dict):
        ok = bool(resp2.get("success") is True) or str(resp2.get("code") or "") == "200"
        msg = str(resp2.get("message") or "")
        code = str(resp2.get("code") or "")
        pts = _extract_points_from_message(msg)
        if ok:
            return {"ok": True, "kind": "success", "message": msg or "checkin_ok", "code": code, "points": pts}
        # Some deployments might use response.success=false
        return {"ok": False, "kind": "failed", "message": msg or "checkin_failed", "code": code}

    # legacy top-level success
    if payload.get("success") is True:
        msg = str(payload.get("message") or "")
        pts = _extract_points_from_message(msg)
        return {"ok": True, "kind": "success", "message": msg or "checkin_ok", "points": pts, "raw": payload}

    if payload.get("success") is False:
        msg = str(payload.get("message") or "")
        desc = str(payload.get("description") or "")
        code = str(payload.get("code") or "")
        already = ("已" in desc and "签到" in desc) or ("明天" in desc)
        if already:
            pts = _extract_points_from_message(desc) or _extract_points_from_message(msg)
            return {
                "ok": True,
                "kind": "already",
                "message": "already_checked_in",
                "description": desc,
                "code": code,
                "points": pts,
                "raw": payload,
            }
        return {"ok": False, "kind": "failed", "message": msg or "checkin_failed", "description": desc, "code": code, "raw": payload}

    # fallback
    return {"ok": True, "kind": "success", "message": "checkin_done", "raw": payload}


def _normalize_checkin_challenge_result(result: dict[str, Any]) -> dict[str, Any]:
    text = " ".join(str(result.get(key) or "") for key in ("message", "description", "code"))
    if result.get("http_status") != 428 and not any(marker in text for marker in ("人机验证", "高频操作")):
        return result

    normalized = dict(result)
    normalized["ok"] = False
    normalized["kind"] = "challenge_required"
    normalized["message"] = str(normalized.get("message") or "HDHive 需要完成人机验证")
    normalized["description"] = str(normalized.get("description") or "HDHive 已触发安全风控，请完成人机验证或等待风控解除后重试。")
    return normalized


def _login_get_cookies(*, username: str, password: str) -> dict[str, str] | None:
    """Backward-compatible wrapper.

    We now centralize login robustness in tg_bot.features.hdhive.auth.
    """

    # login_get_cookies uses the *configured* account. For checkin_account we
    # need to login with the specific account passed in.
    # So we still keep a local login for per-account sign-in.

    # NOTE: For robustness and to avoid code drift, we reuse the same login
    # pipeline by temporarily overriding credentials via direct call.
    from .auth import _do_login_with_bind_token  # local import to avoid circular import

    token, cookies, bind_token = _do_login_with_bind_token(username, password, redirect_path="/")
    if not token:
        biz.fail(
            "❌ HDHive 登录失败：未获取到 token，无法继续签到。建议："
            "检查站点是否风控/验证码；或在后台配置 "
            "HDHIVE_LOGIN_ACTION_ID_OVERRIDE/HDHIVE_TOKEN_COOKIE_NAME 后重试。",
            用户=username,
        )
        return None

    return _HDHiveSessionCookies(cookies, bind_token=bind_token)


def _user_id_from_cookies(cookies: dict[str, str]) -> str:
    value = str(cookies.get("hdh_uid") or "").strip()
    if value.isdigit() and int(value) > 0:
        return value

    token = str(cookies.get("token") or "").strip()
    parts = token.split(".")
    if len(parts) < 2:
        return "0"
    try:
        payload_b64 = parts[1].replace("-", "+").replace("_", "/")
        payload_b64 += "=" * ((4 - len(payload_b64) % 4) % 4)
        payload = json.loads(base64.b64decode(payload_b64))
    except Exception:
        return "0"

    for candidate in (payload.get("user_id"), payload.get("sub")) if isinstance(payload, dict) else ():
        if isinstance(candidate, int) and candidate > 0:
            return str(candidate)
        if isinstance(candidate, str) and candidate.isdigit():
            return candidate
    return "0"


def _checkin_via_signed_api(*, cookies: dict[str, str]) -> dict[str, Any] | None:
    """Run current HDHive check-in API.

    HDHive moved daily check-in from Next Server Actions to signed customer API.
    Return None only when this path is unavailable so caller can fall back to the
    legacy action flow.
    """

    from .signed_api import handshake_secure_session, signed_request_headers

    user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    accept_language = "zh-CN,zh-Hans;q=0.9"
    path = "/api/customer/user/checkin"
    body = b"{}"
    headers = {
        "User-Agent": user_agent,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": accept_language,
        "Content-Type": "application/json",
        "Origin": HDHIVE_BASE_URL,
        "Referer": f"{HDHIVE_BASE_URL}/",
    }
    csrf = str(cookies.get("csrf_access_token") or "").strip()
    if csrf:
        headers["X-CSRF-TOKEN"] = csrf

    try:
        with httpx.Client(headers=headers, cookies=cookies, timeout=20.0, follow_redirects=False) as client:
            session = handshake_secure_session(
                client=client,
                user_agent=user_agent,
                accept_language=accept_language,
                bind_token=str(getattr(cookies, "bind_token", "") or ""),
            )
            signed_headers = signed_request_headers(
                session=session,
                method="POST",
                path=path,
                body=body,
                user_id=_user_id_from_cookies(cookies),
            )
            response = client.post(f"{HDHIVE_BASE_URL}{path}", content=body, headers=signed_headers)
            payload = response.json()
    except Exception as exc:
        biz.warn(
            "⚠️ HDHive 签到：签名 API 调用失败，将回退旧 Server Action 流程。建议：如持续失败请查看网络/站点协议变更。",
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return None

    if isinstance(payload, dict):
        norm = _normalize_checkin_payload(payload)
        if response.status_code >= 400 and norm.get("kind") != "already":
            norm.update(
                ok=False,
                kind="failed",
                message=str(payload.get("message") or f"http_{response.status_code}"),
                code=str(payload.get("code") or response.status_code),
            )
        norm.setdefault("http_status", response.status_code)
        return _normalize_checkin_challenge_result(norm)
    return {"ok": False, "kind": "failed", "message": "invalid_checkin_response", "http_status": response.status_code, "raw": payload}


def _post_checkin_action(*, cookies: httpx.Cookies, headers: dict[str, str], args: list[Any]) -> tuple[httpx.Response, dict[str, Any]]:
    with httpx.Client(headers=headers, cookies=cookies, timeout=20.0, follow_redirects=False) as c:
        resp = c.post(f"{HDHIVE_BASE_URL}/user/dashboard", content=json.dumps(args))
    return resp, _parse_flight_payload(resp.text)


def _signed_checkin_terminal_result(signed_result: dict[str, Any]) -> dict[str, Any] | None:
    signed_result = _normalize_checkin_challenge_result(signed_result)
    if signed_result.get("ok") is True and signed_result.get("kind") == "success":
        biz.ok("✅ HDHive 签到成功。", 提示=str(signed_result.get("message") or "") or None, 积分=signed_result.get("points") or None)
        return signed_result
    if signed_result.get("ok") is True and signed_result.get("kind") == "already":
        biz.ok("✅ HDHive 今日已签到：无需重复操作。", 提示=str(signed_result.get("description") or signed_result.get("message") or "") or None)
        return signed_result
    if signed_result.get("kind") == "challenge_required":
        biz.fail(
            "❌ HDHive 签到被安全风控终止：不会回退旧 Server Action。建议：完成人机验证或等待风控解除后重试。",
            状态码=signed_result.get("http_status"),
            错误=str(signed_result.get("message") or "") or None,
            提示=str(signed_result.get("description") or "") or None,
        )
        return signed_result
    biz.warn(
        "⚠️ HDHive 签到：签名 API 返回失败，将回退旧 Server Action 流程。",
        状态码=signed_result.get("http_status"),
        错误=str(signed_result.get("message") or "") or None,
        提示=str(signed_result.get("description") or "") or None,
    )
    return None


def _action_mismatch_disabled_result(resp: httpx.Response) -> dict[str, Any]:
    biz.fail(
        "❌ HDHive 签到失败：首选动作ID疑似失效，但已关闭自动识别"
        "（HDHIVE_CHECKIN_DISCOVERY_ENABLED=false）。建议："
        "开启自动识别或配置 HDHIVE_CHECKIN_ACTION_ID_OVERRIDE。",
        建议="开启自动识别或配置 HDHIVE_CHECKIN_ACTION_ID_OVERRIDE",
        状态码=resp.status_code,
        content_type=(resp.headers.get("content-type") or ""),
    )
    return {"ok": False, "kind": "failed", "message": "action_id_mismatch", "description": "响应不像正常 Flight"}


def _retry_checkin_action_after_mismatch(
    *,
    cookies: httpx.Cookies,
    headers: dict[str, str],
    args: list[Any],
    resp: httpx.Response,
    payload: dict[str, Any],
    action_id: str,
) -> tuple[httpx.Response, dict[str, Any]] | dict[str, Any]:
    if not _looks_like_action_mismatch(resp, payload):
        return resp, payload
    if not settings_bool(getattr(get_settings(), "HDHIVE_CHECKIN_DISCOVERY_ENABLED", True), default=True):
        return _action_mismatch_disabled_result(resp)

    biz.warn(
        "⚠️ 首选动作ID疑似失效：响应不像正常 Flight，将自动识别最新动作ID并重试。建议：检查登录状态/Cloudflare；如频繁出现可手动覆盖动作ID。",
        动作ID=action_id[:10] + "…",
        状态码=resp.status_code,
        content_type=(resp.headers.get("content-type") or ""),
    )
    action_id2 = _resolve_checkin_action_id(cookies=cookies, force_refresh=False)
    if not action_id2:
        biz.fail(
            "❌ HDHive 签到失败：首选动作ID疑似失效，且未能识别到新的动作ID。建议：稍后重试，或手动配置 HDHIVE_CHECKIN_ACTION_ID_OVERRIDE。",
            建议="可稍后重试，或手动配置 HDHIVE_CHECKIN_ACTION_ID_OVERRIDE",
            状态码=resp.status_code,
            content_type=(resp.headers.get("content-type") or ""),
        )
        return {"ok": False, "kind": "failed", "message": "action_id_discovery_failed"}

    headers["Next-Action"] = action_id2
    biz.step("使用缓存/识别到的动作ID重试签到。")
    resp2, payload2 = _post_checkin_action(cookies=cookies, headers=headers, args=args)
    if not _looks_like_action_mismatch(resp2, payload2):
        return resp2, payload2

    biz.warn(
        "⚠️ HDHive 签到：使用缓存动作ID重试后仍疑似不匹配，将强制刷新动作ID并再尝试一次。建议：如果频繁出现，可能是站点协议变更/风控页/Cloudflare。",
        上次动作ID=action_id2[:10] + "…",
        状态码=resp2.status_code,
        content_type=(resp2.headers.get("content-type") or ""),
    )
    action_id3 = _resolve_checkin_action_id(cookies=cookies, force_refresh=True)
    if not action_id3:
        biz.fail(
            "❌ HDHive 签到失败：强制刷新动作ID仍未识别成功。建议：稍后重试，或手动配置 HDHIVE_CHECKIN_ACTION_ID_OVERRIDE；必要时抓包确认 Flight 响应格式。",
            建议="可稍后重试，或手动配置 HDHIVE_CHECKIN_ACTION_ID_OVERRIDE；必要时抓包确认响应",
        )
        return {"ok": False, "kind": "failed", "message": "action_id_force_refresh_failed"}
    if action_id3 == action_id2:
        biz.fail(
            "❌ HDHive 签到失败：强制刷新后动作ID未发生变化，但响应仍疑似不匹配。建议：检查是否被 Cloudflare/登录页拦截，或站点协议已变更。",
            动作ID=action_id3[:10] + "…",
            状态码=resp2.status_code,
            content_type=(resp2.headers.get("content-type") or ""),
        )
        return {"ok": False, "kind": "failed", "message": "action_id_retry_failed"}

    headers["Next-Action"] = action_id3
    biz.step("使用强制刷新后的动作ID再重试一次签到。")
    resp3, payload3 = _post_checkin_action(cookies=cookies, headers=headers, args=args)
    if not _looks_like_action_mismatch(resp3, payload3):
        return resp3, payload3

    biz.fail(
        "❌ HDHive 签到失败：已强制刷新动作ID并重试，但响应仍不像正常 Flight。建议：检查站点是否返回 Cloudflare/登录页；必要时抓包确认响应格式并更新解析逻辑。",
        建议="可能被挑战页拦截或站点协议变更；请查看响应头/日志并考虑手动抓包更新动作ID",
        状态码=resp3.status_code,
        content_type=(resp3.headers.get("content-type") or ""),
    )
    return {"ok": False, "kind": "failed", "message": "action_id_retry_failed"}


def _finish_checkin_result(payload: dict[str, Any]) -> dict[str, Any]:
    norm = _normalize_checkin_payload(payload if isinstance(payload, dict) else {})
    if norm.get("ok") is True and norm.get("kind") == "success":
        biz.ok("✅ HDHive 签到成功。", 提示=str(norm.get("message") or "") or None, 积分=norm.get("points") or None)
        return norm
    if norm.get("ok") is True and norm.get("kind") == "already":
        biz.ok("✅ HDHive 今日已签到：无需重复操作。", 提示=str(norm.get("description") or norm.get("message") or "") or None)
        return norm
    biz.fail(
        "❌ HDHive 签到失败：服务端返回业务错误。建议：查看 code/message/description 字段判断是否“已签到/频率限制/权限问题”。",
        错误=str(norm.get("message") or "") or None,
        提示=str(norm.get("description") or "") or None,
        code=str(norm.get("code") or "") or None,
    )
    return norm


def checkin_account(*, username: str, password: str) -> dict[str, Any]:
    """Run check-in once for a single account.

    Returns a normalized result:
      {"ok": bool, "kind": "success"|"already"|"failed", "message": str, ...}
    """

    biz.info("▶️ 开始签到流程。")
    biz.step("登录并获取会话 Cookie（token/csrf）。")
    cookies = _login_get_cookies(username=username, password=password)
    if not cookies:
        return {"ok": False, "kind": "failed", "message": "login_failed"}

    args = _parse_checkin_args()
    signed_result = _checkin_via_signed_api(cookies=cookies)
    if signed_result is not None:
        terminal = _signed_checkin_terminal_result(signed_result)
        if terminal is not None:
            return terminal

    action_id = _primary_checkin_action_id()
    biz.step("使用首选动作ID尝试签到（override/缓存/内置）。")
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "text/x-component",
        "Next-Action": action_id,
        "Content-Type": "text/plain;charset=UTF-8",
        "Referer": f"{HDHIVE_BASE_URL}/user/dashboard",
        "Next-Router-State-Tree": build_router_state_tree_for_dashboard(),
        "Origin": HDHIVE_BASE_URL,
    }
    resp, payload = _post_checkin_action(cookies=cookies, headers=headers, args=args)
    retry = _retry_checkin_action_after_mismatch(cookies=cookies, headers=headers, args=args, resp=resp, payload=payload, action_id=action_id)
    if isinstance(retry, dict):
        return retry
    _resp, payload = retry
    return _finish_checkin_result(payload)


_LAST_CHECKIN_TTL_SEC = 60 * 60 * 24 * 45  # 45 days


def _record_last_checkin(username: str, r: dict) -> str:
    """Persist last check-in result for admin UI display (best-effort).

    Key: hdhive:checkin:last:<username>
    Payload: {kind, ok, message, description, ts}

    Note: password is never stored here.
    """

    u = (username or "").strip()
    if not u:
        return ""
    ts = datetime.now().isoformat(timespec="seconds")
    payload = {
        "kind": str(r.get("kind") or ""),
        "ok": bool(r.get("ok") is True),
        "message": str(r.get("message") or ""),
        "description": str(r.get("description") or ""),
        "points": r.get("points", None),
        "ts": ts,
    }
    kv_cache_set_json(f"hdhive:checkin:last:{u}", payload, ttl_sec=_LAST_CHECKIN_TTL_SEC)
    return ts


def checkin_all_accounts(on_result: Callable[[list[dict[str, Any]], int], None] | None = None) -> list[dict[str, Any]]:
    from services.hdhive.checkin_runner import checkin_all_accounts as run_checkin_all_accounts

    return run_checkin_all_accounts(on_result=on_result)
