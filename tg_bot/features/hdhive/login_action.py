"""HDHive login actionId selection (override + discovery + cache).

HDHive is a Next.js app using Server Actions. The login actionId can change
after deploy. Hard-coding it makes login fragile.

This module provides a resilient strategy:
1) Use explicit override if configured.
2) Use cached discovered id if fresh.
3) Best-effort discovery from /login page chunks.
4) Fallback to pinned constant.

Logging follows .kiro/specs/human-readable-logs:
- No silent swallow.
- Any fallback/discovery failure is visible with next steps.
"""

from __future__ import annotations

from typing import Optional

from core.cache import kv_cache_delete, kv_cache_get_json, kv_cache_set_json
from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from tg_bot.common.settings_flags import settings_bool

from .action_discovery import discover_login_action_id
from .constants import LOGIN_ACTION_ID

biz = get_biz_logger(__name__)


def _override_login_action_id() -> str:
    s = get_settings()
    override = str(getattr(s, "HDHIVE_LOGIN_ACTION_ID_OVERRIDE", "") or "").strip()
    return override


def _cache_ttl_sec() -> int:
    s = get_settings()
    try:
        ttl = int(getattr(s, "HDHIVE_LOGIN_DISCOVERY_TTL_SEC", 30 * 86400) or 30 * 86400)
    except (TypeError, ValueError):
        ttl = 30 * 86400
    return max(3600, ttl)


def _cache_get_last() -> Optional[str]:
    v = kv_cache_get_json("hdhive:login_action_id:last")
    if not isinstance(v, dict):
        return None
    aid = str(v.get("action_id") or "").strip()
    return aid or None


def _cache_set_last(*, action_id: str, build_id: str | None, score: int, ts: int) -> None:
    kv_cache_set_json(
        "hdhive:login_action_id:last",
        {"action_id": action_id, "build_id": build_id, "score": score, "ts": ts},
        ttl_sec=_cache_ttl_sec(),
    )
    if build_id:
        kv_cache_set_json(
            f"hdhive:login_action_id:{build_id}",
            {"action_id": action_id, "score": score, "ts": ts},
            ttl_sec=_cache_ttl_sec(),
        )


def invalidate_login_action_id_cache() -> None:
    """Invalidate cached login actionId.

    Used when we detect token acquisition failure. HDHive is a Next.js app and
    actionIds can change after deploy.
    """

    try:
        kv_cache_delete("hdhive:login_action_id:last")
    except Exception:
        # Best-effort only; never crash caller.
        biz.warn_once(
            "⚠️ 清理 HDHive 登录动作ID缓存失败：将继续尝试使用现有动作ID（可能导致登录失败）。建议：检查 KV 存储/权限后重试。",
            key="hdhive:login_action_id:invalidate_failed",
            exc_info=True,
        )


def _cache_key_last_good_fingerprint() -> str:
    return "hdhive:login:fingerprint:last_good"


def get_last_good_login_fingerprint() -> Optional[dict]:
    v = kv_cache_get_json(_cache_key_last_good_fingerprint())
    return v if isinstance(v, dict) else None


def set_last_good_login_fingerprint(fp: dict, *, ttl_sec: int = 90 * 86400) -> None:
    try:
        kv_cache_set_json(_cache_key_last_good_fingerprint(), fp, ttl_sec=max(3600, int(ttl_sec)))
    except Exception:
        biz.warn_once(
            "⚠️ 写入 HDHive 登录指纹缓存失败：将继续运行但下次可能需要重新识别。建议：检查 KV 存储/权限。",
            key="hdhive:login_fingerprint:set_failed",
            exc_info=True,
        )


def get_login_action_id(*, force_refresh: bool = False) -> str:
    """Return login actionId.

    This function is safe to call frequently.
    """

    override = _override_login_action_id()
    if override:
        return override

    s = get_settings()
    discovery_enabled = settings_bool(getattr(s, "HDHIVE_LOGIN_DISCOVERY_ENABLED", True), default=True)
    if not discovery_enabled:
        return LOGIN_ACTION_ID

    if not force_refresh:
        cached = _cache_get_last()
        if cached:
            return cached

    if force_refresh:
        invalidate_login_action_id_cache()

    with biz.entry(domain="HDHive", action="获取登录动作ID"):
        res = discover_login_action_id()
        if res and res.action_id:
            _cache_set_last(action_id=res.action_id, build_id=res.build_id, score=res.score, ts=res.ts)
            return res.action_id

        biz.warn_once(
            "⚠️ 使用内置登录动作ID：自动识别失败，将回退到常量（可能导致登录失败）。建议：如持续失败请在后台配置 HDHIVE_LOGIN_ACTION_ID_OVERRIDE。",
            key="hdhive:login_action_id:discover_failed",
            备用动作ID=LOGIN_ACTION_ID[:10] + "…",
        )
        return LOGIN_ACTION_ID


def build_router_state_tree_for_login() -> str:
    """Return a best-effort Next-Router-State-Tree for /login route.

    Some deployments require this header for Server Actions.
    We use a stable tree structure based on observed route patterns.
    """

    return build_router_state_tree_for_login_variant("auth_safe")


def build_router_state_tree_for_login_variant(kind: str) -> str:
    """Build Next-Router-State-Tree for /login with different variants.

    Why variants:
      - Some HDHive deploys validate this header strictly.
      - Parentheses encoding matters: HAR shows '(auth)' is NOT percent-encoded.

    Supported kinds:
      - auth_safe: (auth)/login, keep () unescaped
      - auth_encoded: (auth)/login, encode everything (including parentheses)
      - app_safe: (app)/login, keep () unescaped
      - none: return empty string (caller may omit header)
    """

    import json
    from urllib.parse import quote

    k = (kind or "").strip().lower()
    if k in ("none", "omit", ""):
        return ""

    group = "(auth)" if k.startswith("auth") else "(app)"
    tree = [
        "",
        {
            "children": [
                group,
                {
                    "children": [
                        "login",
                        {"children": ["__PAGE__", {}, None, None]},
                        None,
                        None,
                    ]
                },
                None,
                None,
            ]
        },
        None,
        None,
        True,
    ]

    raw = json.dumps(tree, separators=(",", ":"), ensure_ascii=False)
    # Keep parentheses unescaped by default (matches HAR: (auth) not %28auth%29).
    if k.endswith("encoded"):
        return quote(raw, safe="")
    return quote(raw, safe="()")


def build_router_state_tree_for_dashboard() -> str:
    """Best-effort tree for /user/dashboard route."""

    import json
    from urllib.parse import quote

    tree = [
        "",
        {
            "children": [
                "(app)",
                {
                    "children": [
                        "user",
                        {
                            "children": [
                                "dashboard",
                                {"children": ["__PAGE__", {}, None, None]},
                                None,
                                None,
                            ]
                        },
                        None,
                        None,
                    ]
                },
                None,
                None,
            ]
        },
        None,
        None,
        True,
    ]
    raw = json.dumps(tree, separators=(",", ":"), ensure_ascii=False)
    return quote(raw, safe="()")
