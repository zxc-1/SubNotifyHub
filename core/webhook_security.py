from __future__ import annotations

import hashlib
import hmac
import ipaddress
from datetime import datetime
from typing import Any, Optional

from fastapi import HTTPException, Request

from core.logging import get_biz_logger
from settings.runtime import get_settings

biz = get_biz_logger(__name__)

_WARNED_TRUST_PROXY_NO_ALLOWLIST = False

# 反向代理没配可信时的提示：私网/本机来源带了代理头，但代理头没被采信（所有请求都按代理的 IP 算）。
# 只留最近一次（进程内，重启清空），给配置页看；同一来源、同一原因只记一条 warn。
_PROXY_HEADERS = ("X-Forwarded-For", "X-Real-IP", "Forwarded")
_PROXY_HINT_WARN_KEYS_MAX = 64
_proxy_header_hint: dict[str, str] | None = None
_proxy_hint_warned: set[tuple[str, str]] = set()


def _settings_bool(value: object, *, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    raw = str(value).strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off", ""}:
        return False
    return bool(value)


def secret_matches(provided: object, expected: object) -> bool:
    """常量时间比较密钥，避免逐字符 `!=` 的时序侧信道；任一侧缺失或为空都视为不匹配。

    先统一编码成 bytes：compare_digest 遇到非 ASCII 的 str 会抛 TypeError，
    surrogatepass 让孤立代理字符也能编码，错误口令只会得到 False，不会变成 500。
    """
    if provided is None or expected is None:
        return False
    provided_text = str(provided)
    expected_text = str(expected)
    if not provided_text or not expected_text:
        return False
    return hmac.compare_digest(provided_text.encode("utf-8", "surrogatepass"), expected_text.encode("utf-8", "surrogatepass"))


def _ip_in_cidrs(ip: str, cidrs: list[str]) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip)
    except (ValueError, TypeError) as e:
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：IP 地址解析失败（已忽略） - ip={ip}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return False
    for cidr in cidrs or []:
        try:
            net = ipaddress.ip_network(str(cidr), strict=False)
        except (ValueError, TypeError) as e:
            biz.warn_once(
                f"⚠️ 非关键异常已忽略：CIDR 网络解析失败（已忽略） - cidr={cidr}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
            continue
        if ip_obj in net:
            return True
    return False


def _untrusted_proxy_reason(settings: Any, peer: str) -> str | None:
    if not getattr(settings, "WEBHOOK_TRUST_PROXY_HEADERS", False):
        return "trust_disabled"
    trusted = list(getattr(settings, "WEBHOOK_TRUSTED_PROXY_IPS", []) or [])
    if not trusted or not _ip_in_cidrs(peer, trusted):
        return "peer_not_trusted"
    return None


def _is_private_or_loopback(peer: str) -> bool:
    try:
        ip = ipaddress.ip_address(peer)
    except (ValueError, TypeError):
        # testclient、unknown 这类不是 IP 的来源不提示
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return ip.is_private or ip.is_loopback


def proxy_header_hint_text(hint: dict[str, str]) -> str:
    """给日志和配置页 Webhook 自检共用的说明。"""
    peer, header = hint["peer"], hint["header"]
    if hint["reason"] == "trust_disabled":
        why = "但没打开「部署在反向代理后面」（WEBHOOK_TRUST_PROXY_HEADERS）"
        fix = f"确认 {peer} 是你的反向代理后打开它，并把 {peer} 填进「可信代理 IP」"
    else:
        why = "但它不在「可信代理 IP」（WEBHOOK_TRUSTED_PROXY_IPS）里"
        fix = f"确认 {peer} 是你的反向代理后，把它填进「可信代理 IP」"
    # 只是推测：私网/本机地址带了代理头，多半是反向代理，但也可能是别的客户端自己加的头
    return (
        f"来自 {peer} 的请求带了 {header}，可能是从反向代理转进来的（按「私网地址带代理头」推测），{why}："
        f"如果是，经它转进来的请求都按 {peer} 计来源 IP，IP 白名单和登录限流都按它算。请{fix}"
    )


def _note_untrusted_proxy_headers(request: Request, client_ip: str, settings: Any) -> None:
    """代理头没被采信时调用：私网/本机来源带了代理头，多半是反向代理没配可信，记下来给配置页提示。"""
    headers = getattr(request, "headers", None) or {}
    header = next((name for name in _PROXY_HEADERS if headers.get(name)), None)
    if header is None or not _is_private_or_loopback(client_ip):
        return
    reason = _untrusted_proxy_reason(settings, client_ip)
    if reason is None:
        return
    global _proxy_header_hint
    hint = {"peer": client_ip, "header": header, "seen_at": datetime.now().astimezone().isoformat(timespec="seconds"), "reason": reason}
    _proxy_header_hint = hint
    key = (reason, client_ip)
    if key in _proxy_hint_warned or len(_proxy_hint_warned) >= _PROXY_HINT_WARN_KEYS_MAX:
        return
    _proxy_hint_warned.add(key)
    # 字段别叫 reason：BizLogger.warn 会按 reason 全局节流 30 秒，换一个代理就被吞了；频率由上面的去重控制。
    biz.warn(
        f"⚠️ 代理头未被采信（配置页 Webhook 面板）：{proxy_header_hint_text(hint)}。建议：只把自己的反向代理填进可信代理，别填客户端网段。",
        stage="webhook_security",
        来源IP=client_ip,
        header=header,
        判定=reason,
    )


def get_proxy_header_hint(settings: Any) -> dict[str, str] | None:
    """最近一次「私网/本机来源带了代理头但没被采信」的记录；按当前配置重算，已改成可信就返回 None。

    配置页 GET /admin/api/config/get 的 settings.webhook_proxy_hint 只读投影用，不能保存。
    """
    hint = _proxy_header_hint
    if hint is None:
        return None
    reason = _untrusted_proxy_reason(settings, hint["peer"])
    if reason is None:
        return None
    return {**hint, "reason": reason}


def reset_proxy_header_hint() -> None:
    """清掉记录和已提示过的来源（测试用）。"""
    global _proxy_header_hint
    _proxy_header_hint = None
    _proxy_hint_warned.clear()


def tg_webhook_secret_token(bot_token: object, path_secret: object) -> str:
    """setWebhook 登记、入站校验共用的 X-Telegram-Bot-Api-Secret-Token。

    HMAC-SHA256(key=TG_BOT_TOKEN, msg=TG_BOT_WEBHOOK_SECRET) 的 hex：64 位、只含 0-9a-f，符合 Telegram
    对 secret_token 的限制；不用新增配置，只拿到 webhook URL 推不出它。任一侧为空返回空串。
    """
    key = str(bot_token or "").strip()
    msg = str(path_secret or "").strip()
    if not key or not msg:
        return ""
    return hmac.new(key.encode("utf-8", "surrogatepass"), msg.encode("utf-8", "surrogatepass"), hashlib.sha256).hexdigest()


def get_remote_ip(request: Request) -> str:
    """Get request source IP (optionally trust proxy headers).

    Security model:
      - If WEBHOOK_TRUST_PROXY_HEADERS is enabled, we ONLY honor X-Forwarded-For / X-Real-IP
        when the immediate peer (request.client.host) is within WEBHOOK_TRUSTED_PROXY_IPS.
      - X-Forwarded-For is read right to left, skipping trusted proxies; the first untrusted
        hop is the client. Its leftmost entries come from the client and are never trusted.
      - If the trusted proxy allowlist is empty, we fall back to the socket peer IP and
        log a warning once.
      - X-Forwarded-For is validated in full, then traversed from right to left until
        the first untrusted address. Client-supplied prefixes are never trusted.
      - Repeated XFF headers form one ordered chain. Malformed/ambiguous headers or
        a chain without a client address return "unknown", which fails IP allowlists.

    This prevents attackers from spoofing XFF when the service is reachable directly.
    The docker entrypoint starts uvicorn with --no-proxy-headers, so request.client is the
    real socket peer and this function is the only place proxy headers are interpreted.
    """
    client_ip = request.client.host if request.client else "unknown"

    s = get_settings()
    if not getattr(s, "WEBHOOK_TRUST_PROXY_HEADERS", False):
        _note_untrusted_proxy_headers(request, client_ip, s)
        return client_ip

    trusted = list(getattr(s, "WEBHOOK_TRUSTED_PROXY_IPS", []) or [])
    if not trusted:
        _note_untrusted_proxy_headers(request, client_ip, s)
        global _WARNED_TRUST_PROXY_NO_ALLOWLIST
        if not _WARNED_TRUST_PROXY_NO_ALLOWLIST:
            _WARNED_TRUST_PROXY_NO_ALLOWLIST = True
            biz.warn(
                "⚠️ 已启用代理头信任但未配置可信代理 IP 列表：将忽略 X-Forwarded-For。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                stage="webhook_security",
                trust_proxy_headers=True,
                trusted_proxy_ips="",
                reason="missing_trusted_proxies",
            )
        return client_ip

    # Only trust proxy headers if the direct peer is a trusted proxy
    if not _ip_in_cidrs(client_ip, trusted):
        _note_untrusted_proxy_headers(request, client_ip, s)
        return client_ip

    xff_values = request.headers.getlist("X-Forwarded-For")
    real_ip_values = request.headers.getlist("X-Real-IP")
    if len(real_ip_values) > 1:
        biz.warn_once("转发请求包含多个 X-Real-IP 头：无法确认客户端来源。请检查代理头配置。")
        return "unknown"
    if xff_values:
        forwarded_ips = [part.strip() for value in xff_values for part in value.split(",")]
    else:
        if not real_ip_values:
            return client_ip
        forwarded_ips = [real_ip_values[0].strip()]

    # Do not skip malformed hops or fall back to another header after an invalid XFF.
    try:
        for forwarded in forwarded_ips:
            ipaddress.ip_address(forwarded)
    except (ValueError, TypeError) as e:
        biz.warn_once(f"转发 IP 链验证失败：无法确认客户端来源，原因={type(e).__name__}。请检查代理头配置。")
        return "unknown"
    for forwarded in reversed(forwarded_ips):
        if not _ip_in_cidrs(forwarded, trusted):
            return forwarded
    biz.warn_once("转发 IP 链仅包含可信代理：无法确认客户端来源。请检查代理头配置。")
    return "unknown"


def _emby_token_candidates(request: Request) -> list[str]:
    """Emby 回调可能带 token 的位置：X-Webhook-Token、Authorization: Bearer、?token=。

    Authorization 只认 Bearer；Basic 和不带 scheme 的值都不当 token。
    """
    scheme, _, credentials = str(request.headers.get("Authorization") or "").strip().partition(" ")
    bearer = credentials.strip() if scheme.lower() == "bearer" else ""
    raw = (request.headers.get("X-Webhook-Token"), bearer, request.query_params.get("token"))
    return [value for value in (str(item or "").strip() for item in raw) if value]


def verify_emby_webhook(request: Request) -> None:
    """Verify /emby/webhook request.

    1) Optional source IP allowlist (WEBHOOK_ALLOWED_IPS)
    2) When WEBHOOK_SECRET is set, require it in X-Webhook-Token, Authorization: Bearer or ?token=
       (Emby's own webhook settings can only carry it in the URL; a reverse proxy can add the header)
    """
    cur_settings = get_settings()
    remote_ip = get_remote_ip(request)

    if cur_settings.WEBHOOK_ALLOWED_IPS:
        try:
            ip_obj = ipaddress.ip_address(remote_ip)
        except Exception as e:
            raise HTTPException(status_code=403, detail="INVALID_REMOTE_IP") from e

        allowed = False
        for cidr in cur_settings.WEBHOOK_ALLOWED_IPS:
            try:
                net = ipaddress.ip_network(cidr, strict=False)
            except (ValueError, TypeError) as e:
                biz.warn_once(
                    f"⚠️ 非关键异常已忽略：Webhook 允许 IP CIDR 解析失败（已忽略） - cidr={cidr}, 原因={type(e).__name__}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                )
                continue
            if ip_obj in net:
                allowed = True
                break

        if not allowed:
            biz.warn("⚠️ Webhook 请求被拒绝：来源 IP 不在允许列表中。", 来源IP=remote_ip)
            raise HTTPException(status_code=403, detail="IP_NOT_ALLOWED")

    if not cur_settings.WEBHOOK_SECRET:
        return

    candidates = _emby_token_candidates(request)
    if not candidates:
        biz.warn(
            "⚠️ Webhook 请求已拒绝：没带 token（X-Webhook-Token 请求头、Authorization: Bearer 或 ?token= 都没有）。"
            "建议：在 Emby 的回调地址末尾加 ?token=<Secret>，或由反向代理加 X-Webhook-Token 请求头。",
            来源IP=remote_ip,
        )
        raise HTTPException(status_code=403, detail="MISSING_TOKEN")

    # 任一位置对上就放行：代理可能给所有上游注入无关的 Authorization，不能因此挡掉 Emby 自带的 ?token=。
    if not any(secret_matches(candidate, cur_settings.WEBHOOK_SECRET) for candidate in candidates):
        # Do not log secrets/tokens.
        biz.warn("⚠️ Webhook 请求已拒绝：token 不匹配。建议：核对 Emby 回调地址或代理请求头里的 Secret 与 WEBHOOK_SECRET 是否一致。", 来源IP=remote_ip)
        raise HTTPException(status_code=403, detail="INVALID_TOKEN")


def _normalize_token(raw: str) -> str:
    """Normalize bearer tokens for comparison.

    Accepts:
      - "Bearer xxx"
      - "xxx"
    Returns the token value with any Bearer prefix stripped.
    """
    s = (raw or "").strip()
    if not s:
        return ""
    if s.lower().startswith("bearer "):
        return s[7:].strip()
    return s


def verify_mediahelp_notify(request: Request, provided_token: Optional[str]) -> None:
    """Protect /notify/mediahelp (MediaHelp/Forward callback) using MEDIAHELP_TOKEN.

    Forward callback is designed to reuse the same secret as MediaHelp (MEDIAHELP_TOKEN).
    We intentionally do **not** require a separate FORWARD_BRIDGE_TOKEN.

    Accepted token locations (first match wins):
      - Header: X-MediaHelp-Token: <token>
      - Header: X-Forward-Token: <token>      (backward compatibility)
      - Query : ?token=<token>
      - Header: Authorization: Bearer <token>  (or raw token)

    NOTE: Many reverse proxies/gateways inject an Authorization header
    (often Basic ...) for unrelated upstreams. To avoid accidental 401s,
    Authorization is treated as a *last resort* and Basic auth is ignored.

    Policy:
      - If MEDIAHELP_TOKEN is set (non-empty), require a matching token.
      - If MEDIAHELP_TOKEN is empty, DENY by default unless MEDIAHELP_ALLOW_PUBLIC_NOTIFY=true.

    Logs never include the token value.
    """
    s = get_settings()
    expected = _normalize_token(str(getattr(s, "MEDIAHELP_TOKEN", "") or ""))

    if not expected:
        allow_public = _settings_bool(getattr(s, "MEDIAHELP_ALLOW_PUBLIC_NOTIFY", False)) or _settings_bool(
            getattr(s, "FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY", False)
        )
        if allow_public:
            return
        remote_ip = get_remote_ip(request)
        biz.warn("⚠️ MediaHelp 通知请求被拒绝：未配置 MEDIAHELP_TOKEN（默认拒绝）。", 来源IP=remote_ip)
        raise HTTPException(status_code=403, detail="MEDIAHELP_TOKEN_REQUIRED")

    hdr_auth = request.headers.get("Authorization")
    hdr_mh = request.headers.get("X-MediaHelp-Token")
    hdr_fw = request.headers.get("X-Forward-Token")
    q_token = request.query_params.get("token")

    auth_candidate = (hdr_auth or "").strip()
    if auth_candidate.lower().startswith("basic "):
        # Gateway-injected Basic auth is almost never intended for this endpoint.
        auth_candidate = ""

    # Prefer explicit tokens; fall back to Authorization only if nothing else is provided.
    provided = _normalize_token((provided_token or hdr_mh or hdr_fw or q_token or auth_candidate or ""))
    if not secret_matches(provided, expected):
        remote_ip = get_remote_ip(request)
        biz.warn("⚠️ MediaHelp 通知请求被拒绝：token 不匹配或缺失。", 来源IP=remote_ip)
        raise HTTPException(status_code=401, detail="invalid or missing mediahelp token")
