"""HDHive business logic."""

from __future__ import annotations

import json
from typing import Any, Literal, Optional, Tuple
from urllib.parse import unquote, urlparse

import httpx

from core.log_helper import log_helper
from core.logging import get_biz_logger
from tg_bot.common.url_patterns import canonical_hdhive_url

from .auth import HDHiveSignedAuthContext, get_signed_auth_context
from .client import decrypt_data, encrypt_params, fetch_page, get_resource_url_v2, unlock_resource_v2
from .constants import HDHIVE_BASE_URL, HDHIVE_GO_API_URL, SHARE_115_DOMAINS
from .errors import HDHiveActionResultUnclear, HDHiveUnlockUncertain, request_maybe_sent
from .parser import extract_media_info, extract_resource_page_payload, extract_security_challenge_path, extract_ssr_data
from .signed_api import handshake_secure_session, signed_request_headers

biz = get_biz_logger(__name__)


class _UnlockMaybeApplied(Exception):
    """解锁请求已经发出去，但没拿到确定的结果：可能已经解锁（扣了积分），不能再换接口重发。"""

    def __init__(self, route: str, detail: str) -> None:
        self.route = route
        self.detail = detail
        super().__init__(f"{route}：{detail}")


class HDHiveSecurityChallengeRequired(RuntimeError):
    def __init__(self, *, page_url: str, challenge_path: str) -> None:
        self.page_url = page_url
        self.challenge_path = challenge_path
        super().__init__("HDHive 账号需要完成安全验证")


def _parse_resource_page_url(url: str) -> tuple[str, str] | None:
    segments = [unquote(segment) for segment in urlparse(str(url or "")).path.split("/") if segment]
    if len(segments) >= 3 and segments[0] == "resource":
        return segments[1], segments[2]
    if len(segments) >= 2 and segments[0] == "resource":
        return "", segments[1]
    return None


def _iter_referer_paths(slug: str, pan_type: str) -> list[str]:
    """Return candidate Next.js route paths for HDHive server-actions.

    HDHive has changed its resource routes over time:
    - legacy: /resource/<pan_type>/<slug>
    - current (observed): /resource/<slug>

    Server-actions are route-bound, so we try both.
    """

    paths: list[str] = []
    if pan_type and pan_type != "unknown":
        paths.append(f"/resource/{pan_type}/{slug}")
    paths.append(f"/resource/{slug}")
    return paths


def _encrypt_with_fallback(params: dict, slug: str, pan_type: str) -> tuple[str, str]:
    """Encrypt params, trying multiple resource routes.

    Notes:
      - Next.js server-actions are route-bound (referer_path matters).
      - 404 既可能是资源路由不存在，也可能是动作ID已更新。
        我们会通过 GET 资源页状态码做区分，避免误判。
      - 不静默吞异常：每次回退/失败都要在日志中可见。
    """

    candidates = _iter_referer_paths(slug, pan_type)
    last_exc: Exception | None = None

    from .client import _get_session_or_raise

    for idx, referer_path in enumerate(candidates):
        try:
            encrypted = encrypt_params(dict(params), referer_path)
            return encrypted, referer_path
        except httpx.HTTPStatusError as e:
            status = e.response.status_code if e.response is not None else None

            if status == 404:
                # Distinguish route missing vs action mismatch.
                route_status = None
                try:
                    with _get_session_or_raise() as c:
                        r = c.get(f"{HDHIVE_BASE_URL}{referer_path}", headers={"Accept": "text/html"})
                        route_status = int(r.status_code)
                except Exception:
                    route_status = None

                next_path = candidates[idx + 1] if idx + 1 < len(candidates) else "无"

                if route_status == 404:
                    biz.warn(
                        "⚠️ HDHive 资源路由不存在：动作调用返回 404，且 GET 资源页也为 404，将自动切换路由重试。"
                        "如果持续出现，请确认资源是否被删除/路由是否已变更。",
                        资源=slug,
                        网盘=pan_type,
                        旧路由=referer_path,
                        新路由=next_path,
                        POST状态码=status,
                        GET状态码=route_status,
                    )
                else:
                    biz.warn(
                        "⚠️ HDHive 动作ID/请求指纹疑似已更新：资源页可访问，但加密动作调用返回 404，将尝试切换路由重试。"
                        "建议：如持续失败请更新程序，或在后台配置 HDHIVE_ENCRYPT_ACTION_ID_OVERRIDE/HDHIVE_DECRYPT_ACTION_ID_OVERRIDE。",
                        资源=slug,
                        网盘=pan_type,
                        旧路由=referer_path,
                        新路由=next_path,
                        POST状态码=status,
                        GET状态码=route_status,
                        响应片段=(e.response.text or "")[:160] if e.response is not None else "",
                    )

                last_exc = e
                continue

            biz.fail(
                "❌ 调用 HDHive 加密服务失败：HTTP 状态异常，无法继续。建议：检查站点可达性/登录态；如近期站点更新请开启动作ID识别或使用 override。",
                资源=slug,
                网盘=pan_type,
                路由=referer_path,
                状态码=status,
                exc=e,
            )
            raise
        except Exception as e:
            biz.fail(
                "❌ 调用 HDHive 加密服务失败：发生未知异常，无法继续。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                资源=slug,
                网盘=pan_type,
                路由=referer_path,
                exc=e,
            )
            raise

    if last_exc:
        biz.fail(
            "❌ HDHive 加密服务调用失败：已尝试所有资源路由仍无法成功。建议：请检查 HDHive 路由是否更新、动作ID是否已变更、Token 是否过期，或稍后重试。",
            资源=slug,
            网盘=pan_type,
            尝试路由=candidates,
            exc=last_exc,
        )
        raise last_exc

    biz.fail(
        "❌ HDHive 加密服务调用失败：已尝试所有资源路由仍无法成功。建议：请检查 HDHive 路由是否更新、动作ID是否已变更、Token 是否过期，或稍后重试。",
        资源=slug,
        网盘=pan_type,
        尝试路由=candidates,
    )
    raise RuntimeError("HDHive encrypt_params failed: no valid referer_path")


def _action_refused(payload: Any) -> bool:
    """资源页接口明确回了失败（response.success 为 False）：HDHive 处理了请求并拒绝，没有解锁。"""

    resp = payload.get("response") if isinstance(payload, dict) else None
    return isinstance(resp, dict) and resp.get("success") is False


def _try_resource_action_v2(
    *,
    slug: str,
    pan_type: str,
    action_call,
    action_label: str,
    success_hint: str,
    stop_when_unclear: bool = False,
) -> dict | None:
    """Try the newer resource-page Server Action flow and return data on success.

    stop_when_unclear=True（解锁用）：请求发出后结果说不准（超时、5xx、空结果、返回格式不认识）时抛 _UnlockMaybeApplied，
    不再回退旧 Go API 重发；只有请求没发出去、或 HDHive 明确拒绝时才回退。
    """
    for referer_path in _iter_referer_paths(slug, pan_type):
        biz.info(f"ℹ️ {action_label}：优先尝试资源页直连（Server Action）。", 资源=slug, 网盘=pan_type, 路由=referer_path)
        try:
            payload = action_call(slug=slug, referer_path=referer_path)
        except httpx.HTTPStatusError as e:
            status = e.response.status_code if e.response is not None else None
            if status == 404:
                biz.warn(
                    f"⚠️ {action_label}失败：路由返回 404，将自动切换资源路由后重试。建议：确认站点路由是否已更新。",
                    资源=slug,
                    网盘=pan_type,
                    路由=referer_path,
                    状态码=status,
                )
                continue

            biz.warn(
                f"⚠️ {action_label}失败：服务端返回错误状态码，将自动回退尝试旧 Go API 流程。建议：检查登录态/网络/站点状态后重试。",
                资源=slug,
                网盘=pan_type,
                路由=referer_path,
                状态码=status,
                响应片段=(e.response.text or "")[:200] if e.response is not None else "",
            )
            break
        except Exception as e:
            if stop_when_unclear and isinstance(e, HDHiveActionResultUnclear):
                raise _UnlockMaybeApplied("资源页接口", str(e)) from e
            biz.warn(
                f"⚠️ {action_label}失败：发生异常，将自动回退尝试旧 Go API 流程。建议：查看 traceback 定位异常原因。",
                资源=slug,
                网盘=pan_type,
                路由=referer_path,
                exc=e,
            )
            break

        if isinstance(payload, dict):
            resp = payload.get("response") if isinstance(payload.get("response"), dict) else None
            if resp and resp.get("success") is True and isinstance(resp.get("data"), dict):
                biz.ok(f"✅ {action_label}成功：资源页直连已返回资源数据。无需操作。", 资源=slug, 网盘=pan_type, 路由=referer_path)
                return resp["data"]

        if _action_refused(payload):
            biz.warn(
                f"⚠️ {action_label}失败：资源页直连返回失败（HDHive 处理了请求并拒绝），将自动回退尝试旧 Go API 流程。",
                资源=slug,
                网盘=pan_type,
                路由=referer_path,
                提示=str(payload["response"].get("message") or "")[:120],
            )
            break
        if stop_when_unclear:
            raise _UnlockMaybeApplied("资源页接口", f"返回格式不认识：{str(payload)[:120]}")

        biz.warn(
            f"⚠️ {action_label}返回格式异常：未找到 response.success/{success_hint}，将自动回退尝试旧 Go API 流程。建议：如持续发生请更新程序或配置 override。",
            资源=slug,
            网盘=pan_type,
            路由=referer_path,
            响应片段=str(payload)[:200],
        )
        break
    return None


class _SignedRequestNotSent(RuntimeError):
    """签名会话握手或请求签名出错：资源请求还没发出去。"""


def _signed_resource_request(
    *,
    context: HDHiveSignedAuthContext,
    operation: Literal["url", "unlock"],
    slug: str,
    encrypted_value: str,
) -> httpx.Response:
    """握手、签名、发资源请求，返回原始响应。握手或签名出错时请求还没发出，抛 _SignedRequestNotSent。"""

    user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    accept_language = "zh-CN,zh-Hans;q=0.9"
    path = f"/api/customer/resources/{slug}/{operation}"
    method = "GET" if operation == "url" else "POST"
    body = b"" if operation == "url" else json.dumps({"data": encrypted_value}, separators=(",", ":")).encode("utf-8")
    headers = {
        "User-Agent": user_agent,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": accept_language,
        "Content-Type": "application/json",
        "Origin": HDHIVE_BASE_URL,
        "Referer": f"{HDHIVE_BASE_URL}/",
    }

    with httpx.Client(headers=headers, cookies=context.cookies, timeout=20.0, follow_redirects=False) as client:
        try:
            session = handshake_secure_session(
                client=client,
                user_agent=user_agent,
                accept_language=accept_language,
                bind_token=context.bind_token,
            )
            request_headers = signed_request_headers(
                session=session,
                method=method,
                path=path,
                body=body,
                user_id=context.user_id,
            )
        except Exception as exc:
            raise _SignedRequestNotSent(f"签名会话握手失败，{operation} 请求没有发出：{type(exc).__name__}: {exc}") from exc
        url = f"{HDHIVE_BASE_URL}{path}"
        if operation == "url":
            return client.get(url, headers=request_headers)
        return client.post(url, content=body, headers=request_headers)


def _call_signed_resource_api(
    *,
    context: HDHiveSignedAuthContext,
    operation: Literal["url", "unlock"],
    slug: str,
    encrypted_value: str,
) -> dict[str, Any]:
    response = _signed_resource_request(context=context, operation=operation, slug=slug, encrypted_value=encrypted_value)
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"HDHive signed resource API returned {type(payload).__name__}")
    return payload


def _try_signed_resource_api(
    *,
    slug: str,
    pan_type: str,
    operation: Literal["url"],
) -> dict | None:
    """签名接口取资源链接（不扣分），失败就交给兼容链路。

    解锁走 _try_signed_unlock：解锁请求发出去以后结果说不准时，不能像这里一样换兼容链路重发。
    """
    context = get_signed_auth_context()
    if context is None:
        return None

    referer_path = ""
    try:
        # Current signed API resolves the resource by its path slug. Requiring
        # the removed legacy encrypt Server Action here defeats the signed
        # path and sends the request into the obsolete 404 fallback chain.
        encrypted_value = ""
        payload = _call_signed_resource_api(
            context=context,
            operation=operation,
            slug=slug,
            encrypted_value=encrypted_value,
        )
    except Exception as exc:
        biz.warn(
            "⚠️ HDHive 签名资源 API 调用失败：将尝试兼容链路。建议：如持续失败请检查登录安全验证或站点协议变化。",
            资源=slug,
            网盘=pan_type,
            操作=operation,
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return None

    if payload.get("success") is not True:
        biz.warn(
            "⚠️ HDHive 签名资源 API 返回业务失败：将回退到兼容链路。",
            资源=slug,
            网盘=pan_type,
            操作=operation,
            状态码=payload.get("code"),
            提示=payload.get("message"),
        )
        return None

    data = payload.get("data")
    if isinstance(data, dict):
        return data
    if isinstance(data, str):
        try:
            return decrypt_data(data, referer_path)
        except Exception as exc:
            biz.warn(
                "⚠️ HDHive 签名资源 API 返回旧版加密数据但解密失败：将回退到兼容链路。",
                资源=slug,
                网盘=pan_type,
                操作=operation,
                exc_info=(type(exc), exc, exc.__traceback__),
            )
            return None
    return None


def _has_link(data: Any) -> bool:
    return isinstance(data, dict) and bool(data.get("url") or data.get("full_url"))


def _check_unlocked_before_unlock(*, slug: str, pan_type: str) -> tuple[dict | None, bool]:
    """解锁前先用不扣分的签名接口查一次链接，返回 (查到的资源数据, 查得了吗)。

    查到链接说明已经解锁过（上次结果说不准、或者在网页上解锁过），直接用，不再发解锁请求。没有签名会话时查不了。
    """
    context = get_signed_auth_context()
    if context is None:
        return None, False
    try:
        payload = _call_signed_resource_api(context=context, operation="url", slug=slug, encrypted_value="")
    except Exception as exc:
        biz.warn(
            "⚠️ 解锁前查询资源是否已解锁失败：继续发解锁请求。建议：如持续出现，检查 HDHive 登录安全验证或网络。",
            资源=slug,
            网盘=pan_type,
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return None, True
    data = payload.get("data")
    if payload.get("success") is True and _has_link(data):
        biz.ok("✅ 资源已经解锁过：直接用查到的链接，不再发解锁请求。无需操作。", 资源=slug, 网盘=pan_type)
        return data, True
    return None, True


@log_helper
def _warn_unlock_not_applied(route: str, *, slug: str, pan_type: str, reason: str, exc: BaseException | None = None, **fields: Any) -> None:
    biz.warn(
        f"⚠️ HDHive {route}这次没有解锁（{reason}）：将自动换下一条链路解锁，无需操作。",
        资源=slug,
        网盘=pan_type,
        exc=exc,
        **{key: value for key, value in fields.items() if value is not None},
    )


def _signed_unlock_data(payload: dict, *, referer_path: str, slug: str, pan_type: str) -> dict:
    """签名接口已经回了解锁成功：取出资源数据；解不开旧版加密数据时只报成功，链接交给不扣分的接口去取。"""

    data = payload.get("data")
    if isinstance(data, dict):
        return data
    if isinstance(data, str):
        try:
            return decrypt_data(data, referer_path)
        except Exception as exc:
            biz.warn(
                "⚠️ HDHive 已经解锁，但解不开返回的旧版加密数据：不再重发解锁，将自动改用不扣分的接口取链接。建议：如持续出现请更新程序。",
                资源=slug,
                网盘=pan_type,
                exc_info=(type(exc), exc, exc.__traceback__),
            )
    return {"success": True, "message": payload.get("message"), "code": payload.get("code")}


def _read_signed_unlock_response(response: Any, *, referer_path: str, slug: str, pan_type: str) -> dict | None:
    status = int(response.status_code)
    try:
        payload = response.json()
    except ValueError:
        payload = None
    message = payload.get("message") if isinstance(payload, dict) else None
    if 400 <= status < 500:
        # 4xx：请求被拒（未授权、限流、接口不存在等），没有执行
        _warn_unlock_not_applied("签名接口", slug=slug, pan_type=pan_type, reason=f"HTTP {status}", 提示=message)
        return None
    if status >= 500:
        raise _UnlockMaybeApplied("签名接口", f"服务端返回 HTTP {status}")
    if not isinstance(payload, dict) or not isinstance(payload.get("success"), bool):
        shape = "不是 JSON 对象" if not isinstance(payload, dict) else "里没有 success"
        raise _UnlockMaybeApplied("签名接口", f"HTTP {status}，返回{shape}")
    if payload["success"] is False:
        _warn_unlock_not_applied("签名接口", slug=slug, pan_type=pan_type, reason="HDHive 回了失败", 状态码=payload.get("code"), 提示=message)
        return None
    return _signed_unlock_data(payload, referer_path=referer_path, slug=slug, pan_type=pan_type)


def _try_signed_unlock(*, slug: str, pan_type: str) -> dict | None:
    """签名接口解锁。

    返回解锁结果；返回 None 表示这次肯定没解锁（请求没发出去，或 HDHive 明确拒绝），可以换兼容链路；
    请求发出去以后结果说不准时抛 _UnlockMaybeApplied，调用方不能再换接口重发。
    """
    context = get_signed_auth_context()
    if context is None:
        return None
    try:
        encrypted_value, referer_path = _encrypt_with_fallback({}, slug, pan_type)
    except Exception as exc:
        _warn_unlock_not_applied("签名接口", slug=slug, pan_type=pan_type, reason="加密解锁参数失败，解锁请求没有发出", exc=exc)
        return None
    try:
        response = _signed_resource_request(context=context, operation="unlock", slug=slug, encrypted_value=encrypted_value)
    except _SignedRequestNotSent as exc:
        _warn_unlock_not_applied("签名接口", slug=slug, pan_type=pan_type, reason="签名会话握手失败，解锁请求没有发出", exc=exc)
        return None
    except Exception as exc:
        if request_maybe_sent(exc):
            raise _UnlockMaybeApplied("签名接口", f"请求发出后出错：{type(exc).__name__}") from exc
        _warn_unlock_not_applied("签名接口", slug=slug, pan_type=pan_type, reason="连接没建好，解锁请求没有发出", exc=exc)
        return None
    return _read_signed_unlock_response(response, referer_path=referer_path, slug=slug, pan_type=pan_type)


def _settle_uncertain_unlock(*, slug: str, pan_type: str, uncertain: _UnlockMaybeApplied, retry_checks_first: bool) -> dict:
    """解锁请求发出去以后结果说不准：不换接口重发，改用不扣分的接口查链接，查不到就抛 HDHiveUnlockUncertain。"""

    biz.warn(
        "⚠️ HDHive 解锁结果说不准：请求可能已经到了 HDHive，为了不重复扣积分不再换接口重发，改用不扣分的接口查链接。",
        资源=slug,
        网盘=pan_type,
        接口=uncertain.route,
        原因=uncertain.detail,
    )
    try:
        result = get_resource_url(slug, pan_type)
    except Exception as exc:
        biz.warn(
            "⚠️ 查询解锁结果也失败了：不知道这次有没有解锁成功，已提示用户稍后重试。",
            资源=slug,
            网盘=pan_type,
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        raise HDHiveUnlockUncertain(retry_checks_first=retry_checks_first) from uncertain
    if _has_link(result):
        biz.ok("✅ 解锁其实已经成功：不扣分的接口查到了链接。无需操作。", 资源=slug, 网盘=pan_type)
        return result
    biz.warn("⚠️ 查询解锁结果：还没查到链接，不知道这次有没有解锁成功，已提示用户稍后重试。", 资源=slug, 网盘=pan_type)
    raise HDHiveUnlockUncertain(retry_checks_first=retry_checks_first) from uncertain


def fetch_main_page(url: str) -> Tuple[Optional[dict], dict]:
    # 旧域名 hdhive.com 的链接换成现在的域名，安全验证按钮也指向这里
    url = canonical_hdhive_url(url) or url
    biz.info("ℹ️ 请求 HDHive 页面：开始拉取页面 HTML 以提取资源信息。", 地址=url)
    resp = fetch_page(url)
    challenge_path = extract_security_challenge_path(resp.text)
    if challenge_path:
        biz.warn(
            "⚠️ HDHive 页面要求账号安全验证：已停止解析，等待用户在浏览器完成验证后重试。",
            地址=url,
        )
        raise HDHiveSecurityChallengeRequired(page_url=url, challenge_path=challenge_path)

    group_data = extract_ssr_data(resp.text)
    if not group_data:
        resource_page = _parse_resource_page_url(url)
        if resource_page is not None:
            pan_type_hint, slug = resource_page
            resource_payload = extract_resource_page_payload(resp.text, slug=slug)
            resource_error = resource_payload.get("error") if resource_payload else None
            if isinstance(resource_error, dict) and resource_error.get("code") == "action_proof_challenge_failed":
                biz.warn(
                    "⚠️ HDHive 资源页面的 proof challenge 验证失败：已停止解析，等待用户完成安全验证后重试。",
                    地址=url,
                    错误码=resource_error.get("code"),
                )
                raise HDHiveSecurityChallengeRequired(page_url=url, challenge_path="/security-check")

            direct_resource = resource_payload.get("data") if resource_payload else None
            if direct_resource:
                resource = dict(direct_resource)
                resource.setdefault("slug", slug)
                if "is_unlocked" not in resource:
                    resource["is_unlocked"] = bool(resource.get("full_url") or resource.get("url"))
                pan_type = pan_type_hint or str(resource.get("website") or "unknown")
                group_data = {pan_type: [resource]}
                biz.ok(
                    "✅ 资源页面解析成功：已从当前 Flight data 合同提取单个资源。无需操作。",
                    地址=url,
                    资源=slug,
                    网盘=pan_type,
                )

    if group_data:
        media_info = extract_media_info(group_data)
        pan_count = sum(1 for v in group_data.values() if v)
        total = sum(len(v) for v in group_data.values() if v)
        biz.ok("✅ 页面解析成功：已提取 SSR 数据并解析出资源条目。无需操作。", 网盘数=pan_count, 资源数=total, 影片=media_info.get("name", ""))
    else:
        media_info = {"name": "", "year": "", "type": ""}
        biz.warn("⚠️ 页面解析不完整：未找到 groupData，可能需要重新登录 HDHive。建议检查登录状态或重新获取 Cookie。", 地址=url)

    return group_data, media_info


def get_resource_url(slug: str, pan_type: str) -> dict:
    """Get resource URL for free/already-unlocked resources.

    Priority:
      1) 当前签名 customer API（handshake + path-signed GET）
      2) 资源页 Server Action 兼容链路
      3) 旧 Go API 获取链接（encrypt -> go-api -> decrypt）
    """

    result = _try_signed_resource_api(slug=slug, pan_type=pan_type, operation="url")
    if result is not None:
        biz.ok("✅ 资源链接获取成功：签名 API 已返回资源数据。无需操作。", 资源=slug, 网盘=pan_type)
        return result

    result = _try_resource_action_v2(
        slug=slug,
        pan_type=pan_type,
        action_call=get_resource_url_v2,
        action_label="获取资源链接",
        success_hint="data.url",
    )
    if result is not None:
        return result

    # 2) Fallback to legacy Go API flow.
    biz.info("ℹ️ 获取资源链接：开始回退到旧 Go API 获取资源直链/分享链接。", 资源=slug, 网盘=pan_type)
    encrypted_query, referer_path = _encrypt_with_fallback({"slug": slug}, slug, pan_type)

    from .client import _get_session_or_raise

    try:
        with _get_session_or_raise() as c:
            resp = c.get(
                f"{HDHIVE_GO_API_URL}/customer/resources/{slug}/url",
                params={"query": encrypted_query},
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPStatusError as e:
        status = e.response.status_code if e.response is not None else None
        biz.fail(
            "❌ 获取 HDHive 资源链接失败：Go API 返回 HTTP 错误。建议：请检查 HDHive 是否可访问、账号是否有效，或稍后重试。",
            资源=slug,
            网盘=pan_type,
            路由=referer_path,
            状态码=status,
            exc=e,
        )
        raise
    except Exception as e:
        biz.fail(
            "❌ 获取 HDHive 资源链接失败：请求 Go API 时发生异常。",
            资源=slug,
            网盘=pan_type,
            路由=referer_path,
            exc=e,
        )
        raise

    if data.get("success") and isinstance(data.get("data"), str):
        try:
            result = decrypt_data(data["data"], referer_path)
        except Exception as e:
            biz.fail(
                "❌ 获取 HDHive 资源链接失败：解密返回数据时发生异常。建议：可能是页面路由或 server-action 已更新，请更新程序或配置 override。",
                资源=slug,
                网盘=pan_type,
                路由=referer_path,
                exc=e,
            )
            raise
        biz.ok("✅ 资源链接获取成功：已解析出可用资源链接。无需操作。", 资源=slug)
        return result

    biz.warn("⚠️ 获取资源链接失败：Go API 返回业务错误码，无法解析出链接。建议稍后重试或检查账号状态。", 资源=slug, 状态码=data.get("code"))
    return data


def _read_go_unlock_response(resp: Any, *, referer_path: str, slug: str, pan_type: str) -> dict:
    if int(resp.status_code) >= 500:
        raise _UnlockMaybeApplied("旧接口", f"服务端返回 HTTP {resp.status_code}")
    try:
        resp.raise_for_status()
    except httpx.HTTPStatusError as e:
        biz.fail(
            "❌ 解锁 HDHive 付费资源失败：Go API 返回 HTTP 错误。建议：检查账号权限/余额/积分或稍后重试。",
            资源=slug,
            网盘=pan_type,
            路由=referer_path,
            状态码=resp.status_code,
            exc=e,
        )
        raise
    try:
        data = resp.json()
    except ValueError as e:
        raise _UnlockMaybeApplied("旧接口", "返回不是 JSON") from e
    if not isinstance(data, dict) or not isinstance(data.get("success"), bool):
        raise _UnlockMaybeApplied("旧接口", f"返回格式不认识：{str(data)[:120]}")

    if data["success"] and isinstance(data.get("data"), str):
        try:
            result = decrypt_data(data["data"], referer_path)
        except Exception as e:
            biz.warn(
                "⚠️ HDHive 已经解锁，但解不开 Go API 返回的加密数据：不再重发解锁，将自动改用不扣分的接口取链接。建议：如持续出现请更新程序。",
                资源=slug,
                网盘=pan_type,
                路由=referer_path,
                exc=e,
            )
            return {"success": True, "message": data.get("message"), "code": data.get("code")}
        biz.ok("✅ 解锁成功：已完成解锁并解析出资源链接。无需操作。", 资源=slug)
        return result

    if not data["success"]:
        biz.warn("⚠️ 解锁失败：Go API 返回业务错误码，未能解锁资源。建议检查账号权限/余额或稍后重试。", 资源=slug, 状态码=data.get("code"))
    return data


def _unlock_via_go_api(slug: str, pan_type: str) -> dict:
    """旧 Go API 解锁（encrypt -> go-api -> decrypt），最后一条链路。请求发出后结果说不准时抛 _UnlockMaybeApplied。"""

    biz.info("ℹ️ 解锁付费资源：开始回退到旧 Go API 解锁并获取资源链接。", 资源=slug, 网盘=pan_type)
    encrypted_data, referer_path = _encrypt_with_fallback({}, slug, pan_type)

    from .client import _get_session_or_raise

    try:
        with _get_session_or_raise() as c:
            resp = c.post(
                f"{HDHIVE_GO_API_URL}/customer/resources/{slug}/unlock",
                json={"data": encrypted_data},
            )
    except Exception as e:
        if isinstance(e, httpx.HTTPError) and request_maybe_sent(e):
            raise _UnlockMaybeApplied("旧接口", f"请求发出后出错：{type(e).__name__}") from e
        biz.fail(
            "❌ 解锁 HDHive 付费资源失败：请求 Go API 时发生异常。",
            资源=slug,
            网盘=pan_type,
            路由=referer_path,
            exc=e,
        )
        raise
    return _read_go_unlock_response(resp, referer_path=referer_path, slug=slug, pan_type=pan_type)


def unlock_resource(slug: str, pan_type: str) -> dict:
    """Unlock a paid resource.

    Priority:
      0) 先用不扣分的签名接口查一次链接：已经解锁过就直接用
      1) 当前签名 customer API
      2) 资源页 Server Action 兼容链路
      3) 旧 Go API 解锁（encrypt -> go-api -> decrypt）

    只有确定这次没解锁（请求没发出去，或 HDHive 明确拒绝）才换下一条链路。请求发出去以后结果说不准
    （超时、5xx、空结果、返回格式不认识）时不再换接口重发，免得重复扣积分：改用不扣分的接口查链接，
    查不到就抛 HDHiveUnlockUncertain。
    """

    unlocked, retry_checks_first = _check_unlocked_before_unlock(slug=slug, pan_type=pan_type)
    if unlocked is not None:
        return unlocked

    try:
        result = _try_signed_unlock(slug=slug, pan_type=pan_type)
        if result is not None:
            biz.ok("✅ 资源解锁成功：签名 API 已处理完成。无需操作。", 资源=slug, 网盘=pan_type)
            return result

        result = _try_resource_action_v2(
            slug=slug,
            pan_type=pan_type,
            action_call=unlock_resource_v2,
            action_label="解锁付费资源",
            success_hint="data",
            stop_when_unclear=True,
        )
        if result is not None:
            return result

        return _unlock_via_go_api(slug, pan_type)
    except _UnlockMaybeApplied as uncertain:
        return _settle_uncertain_unlock(slug=slug, pan_type=pan_type, uncertain=uncertain, retry_checks_first=retry_checks_first)


def is_115_url(url: str) -> bool:
    u = (url or "").lower()
    return any(d in u for d in SHARE_115_DOMAINS)


def build_full_url(data: dict) -> str:
    url = data.get("full_url") or data.get("url", "")
    code = data.get("access_code", "")
    if url and code and f"password={code}" not in url:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}password={code}"
    return url
