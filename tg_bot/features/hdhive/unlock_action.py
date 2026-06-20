"""HDHive resource unlock server-actionId selection (override + discovery + cache).

2026-03: HDHive 资源页 /resource/... 提供了直接解锁的 Server Action（Flight 返回 full_url/access_code）。
该动作ID会随站点部署变化。

策略（与 login_action/checkin 一致）：
1) 使用 override（手动指定）
2) 使用缓存（kv_cache）
3) 自动识别（best-effort + 轻量验证）
4) 回退到空字符串（由调用方决定是否走旧 Go API 流程）

日志遵循 .kiro/specs/human-readable-logs：
- 不静默吞异常
- 失败给出建议与关键上下文
"""

from __future__ import annotations

from typing import Optional

from core.bool_flags import parse_bool_flag
from core.cache import kv_cache_delete, kv_cache_get_json, kv_cache_set_json
from core.logging import get_biz_logger
from ports.settings_provider import get_settings

from .action_discovery import discover_resource_unlock_action_id
from .auth import build_token_cookies, get_token

biz = get_biz_logger(__name__)


def _route_kind(referer_path: str) -> str:
    p = (referer_path or "").split("?", 1)[0].strip("/")
    seg = [s for s in p.split("/") if s]
    if len(seg) == 3 and seg[0] == "resource":
        return "resource_pan"
    if len(seg) == 2 and seg[0] == "resource":
        return "resource_slug"
    return "generic"


def _override_action_id() -> str:
    s = get_settings()
    return str(getattr(s, "HDHIVE_RESOURCE_UNLOCK_ACTION_ID_OVERRIDE", "") or "").strip()


def _discovery_enabled() -> bool:
    s = get_settings()
    return parse_bool_flag(getattr(s, "HDHIVE_RESOURCE_UNLOCK_DISCOVERY_ENABLED", True), default=True)


def _cache_ttl_sec() -> int:
    s = get_settings()
    try:
        ttl = int(getattr(s, "HDHIVE_RESOURCE_UNLOCK_DISCOVERY_TTL_SEC", 30 * 86400) or 30 * 86400)
    except (TypeError, ValueError):
        ttl = 30 * 86400
    return max(3600, ttl)


def _cache_key_last(kind: str) -> str:
    return f"hdhive:resource_unlock_action_id:last:{kind}"


def _cache_get_last(kind: str) -> Optional[str]:
    v = kv_cache_get_json(_cache_key_last(kind))
    if not isinstance(v, dict):
        return None
    aid = str(v.get("action_id") or "").strip()
    return aid or None


def _cache_set_last(*, kind: str, action_id: str, build_id: str | None, score: int, ts: int) -> None:
    kv_cache_set_json(
        _cache_key_last(kind),
        {"action_id": action_id, "build_id": build_id, "score": score, "ts": ts},
        ttl_sec=_cache_ttl_sec(),
    )


def invalidate_resource_unlock_action_id_cache(referer_path: str) -> None:
    kind = _route_kind(referer_path)
    try:
        kv_cache_delete(_cache_key_last(kind))
    except Exception:
        biz.warn_once(
            "⚠️ 清理 HDHive 资源解锁动作ID缓存失败：将继续尝试使用现有动作ID（可能导致解锁失败）。建议：检查 KV 存储/权限。",
            key=f"hdhive:resource_unlock_action_id:invalidate_failed:{kind}",
            exc_info=True,
        )


def get_resource_unlock_action_id(*, referer_path: str, slug: str, force_refresh: bool = False) -> str:
    """Return unlock action id for a resource route.

    Returns empty string if discovery is disabled or fails (caller may fallback).
    """

    override = _override_action_id()
    if override:
        return override

    if not _discovery_enabled():
        return ""

    kind = _route_kind(referer_path)

    if not force_refresh:
        cached = _cache_get_last(kind)
        if cached:
            return cached

    if force_refresh:
        invalidate_resource_unlock_action_id_cache(referer_path)

    # Ensure we have token (discovery needs auth cookies)
    token = get_token()
    if not token:
        biz.warn(
            "⚠️ 无法识别资源解锁动作ID：当前未登录（token 缺失）。将返回空动作ID，后续可能走旧 Go API 流程。建议：检查 HDHIVE_ACCOUNTS 或登录日志。",
            资源=slug,
            路由=referer_path,
        )
        return ""

    with biz.entry(domain="HDHive", action="识别资源解锁动作ID"):
        res = discover_resource_unlock_action_id(referer_path=referer_path, slug=slug, cookies=build_token_cookies(token))
        if res and res.action_id:
            _cache_set_last(kind=kind, action_id=res.action_id, build_id=res.build_id, score=res.score, ts=res.ts)
            return res.action_id

        biz.warn_once(
            "⚠️ 识别资源解锁动作ID失败：将返回空动作ID（后续会尝试回退到旧 Go API 流程）。建议："
            "如持续失败可在后台配置 HDHIVE_RESOURCE_UNLOCK_ACTION_ID_OVERRIDE，或更新抓包/识别逻辑。",
            key=f"hdhive:resource_unlock_action_id:discover_failed:{kind}",
            资源=slug,
            路由=referer_path,
        )
        return ""
