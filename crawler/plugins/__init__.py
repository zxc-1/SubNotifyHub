from __future__ import annotations

from typing import Dict

from crawler.plugins.base import SourcePlugin

# Anti-bot heavy source (unified)
from crawler.plugins.sehuatang import SehuatangPlugin
from crawler.plugins.t66y import T66yPlugin
from crawler.plugins.x1080x import X1080xPlugin


def build_plugins(ctx: dict) -> Dict[str, SourcePlugin]:
    """Instantiate enabled plugins.

    All plugins are lightweight; they should not start background tasks here.
    """

    plugins: Dict[str, SourcePlugin] = {
        "t66y": T66yPlugin(ctx),
        "sehuatang": SehuatangPlugin(ctx),
        "x1080x": X1080xPlugin(ctx),
    }
    return plugins


_CACHED: dict[tuple, Dict[str, SourcePlugin]] = {}


def _cache_value(ctx: dict, key: str) -> str:
    if key not in ctx:
        return "__missing__"
    return str(ctx.get(key))


def _cache_key(ctx: dict) -> tuple:
    """Build a cache key that changes when runtime config (UI overrides) changes.

    The crawler worker hot-reloads several fields into ctx on each poll loop.
    Without including them in the cache key, plugin instances would keep using
    stale config until the process restarts.
    """

    svc = ctx.get("_crawler_service")
    # Use id(svc) to avoid cross-service reuse.
    return (
        id(svc) if svc is not None else 0,
        str(ctx.get("t66y_base_url") or ""),
        str(ctx.get("sehuatang_domain") or ""),
        str(ctx.get("sehuatang_base_url") or ""),
        # network/runtime hot reload
        str(ctx.get("network_user_agent") or ""),
        str(ctx.get("network_proxy_url") or ""),
        str(ctx.get("network_timeout_s") or ""),
        # sehuatang runtime
        str(ctx.get("sehuatang_discover_mode") or ""),
        str(ctx.get("sehuatang_page_limit") or ""),
        # x1080x runtime
        str(ctx.get("x1080x_base_url") or ""),
        str(ctx.get("x1080x_fid") or ""),
        str(ctx.get("x1080x_page_limit") or ""),
        str(ctx.get("crawler_circuit_fail_threshold") or ""),
        str(ctx.get("crawler_circuit_cool_down_s") or ""),
        str(ctx.get("crawler_circuit_cool_down_jitter_s") or ""),
        str(ctx.get("sehuatang_section_map") or ""),
        str(ctx.get("x1080x_section_map") or ""),
        _cache_value(ctx, "web_access_enabled"),
        _cache_value(ctx, "web_access_timeout_s"),
        _cache_value(ctx, "web_access_max_attempts"),
        _cache_value(ctx, "web_access_session_ttl_s"),
        _cache_value(ctx, "web_access_preheat_enabled"),
        _cache_value(ctx, "web_access_preheat_interval_s"),
    )


def get_plugins(ctx: dict) -> Dict[str, SourcePlugin]:
    """Return plugin instances cached per-process.

    Plugins are stateless (or only hold lightweight cookies), so we reuse
    instances to reduce overhead.
    """
    key = _cache_key(ctx)
    if key not in _CACHED:
        _CACHED[key] = build_plugins(ctx)
    return _CACHED[key]
