from __future__ import annotations

import hashlib
import re
from typing import Any
from urllib.parse import urlparse

from .internal_stealth import default_locale, default_timezone, session_profile_dir
from .models import AccessPolicy, PageRequest


def _slug(value: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9]+", "-", str(value or "").strip().lower()).strip("-")
    return normalized or "site"


def _ctx_override(ctx: dict[str, Any], *, source: str, key: str) -> Any:
    source_key = f"{_slug(source)}_{key}"
    if source_key in ctx:
        return ctx.get(source_key)
    return ctx.get(key)


def _parse_optional_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return None


def _parse_optional_int(value: Any) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except Exception:
        return None


def _coerce_positive_float(value: Any, default: float) -> float:
    try:
        number = float(value)
    except Exception:
        number = default
    return max(0.0, number)


def _coerce_positive_int(value: Any, default: int, minimum: int = 1) -> int:
    try:
        number = int(value)
    except Exception:
        number = default
    return max(minimum, number)


def resolve_web_access_controls(base_ctx: dict[str, Any] | None) -> dict[str, Any]:
    ctx = dict(base_ctx or {})
    enabled_raw = ctx.get("web_access_enabled", True)
    enabled = True if _parse_optional_bool(enabled_raw) is None else bool(_parse_optional_bool(enabled_raw))
    timeout_s = _coerce_positive_float(
        ctx.get("web_access_timeout_s", ctx.get("network_timeout_s", 25.0)),
        default=25.0,
    )
    max_attempts = _coerce_positive_int(
        ctx.get("web_access_max_attempts", 3),
        default=3,
        minimum=1,
    )
    session_ttl_s = _coerce_positive_float(
        ctx.get("web_access_session_ttl_s", 3600.0),
        default=3600.0,
    )
    preheat_enabled_raw = ctx.get("web_access_preheat_enabled", False)
    preheat_enabled = False if _parse_optional_bool(preheat_enabled_raw) is None else bool(_parse_optional_bool(preheat_enabled_raw))
    preheat_interval_s = _coerce_positive_float(
        ctx.get("web_access_preheat_interval_s", 900.0),
        default=900.0,
    )
    return {
        "enabled": enabled,
        "timeout_s": timeout_s,
        "max_attempts": max_attempts,
        "session_ttl_s": session_ttl_s,
        "preheat_enabled": preheat_enabled,
        "preheat_interval_s": preheat_interval_s,
    }


def build_stealth_profile(
    *,
    request: PageRequest,
    policy: AccessPolicy,
    base_ctx: dict[str, Any] | None,
    backend_name: str,
) -> dict[str, Any]:
    ctx = dict(base_ctx or {})
    backend_config = dict(policy.stealth_configs.get(backend_name, {}))

    explicit_browser_ua = str(_ctx_override(ctx, source=request.source, key="browser_user_agent") or "").strip() or None
    use_network_ua_raw = _ctx_override(ctx, source=request.source, key="browser_use_network_user_agent")
    use_network_ua = _parse_optional_bool(use_network_ua_raw)
    if use_network_ua is None:
        cfg_use_network = backend_config.get("use_network_user_agent")
        use_network_ua = True if _parse_optional_bool(cfg_use_network) is None else bool(_parse_optional_bool(cfg_use_network))

    network_user_agent = str(ctx.get("network_user_agent") or "").strip() or None
    configured_user_agent = str(backend_config.get("user_agent") or "").strip() or None
    user_agent = explicit_browser_ua or (network_user_agent if use_network_ua else None) or configured_user_agent

    proxy = str(ctx.get("network_proxy_url") or backend_config.get("proxy") or "").strip() or None
    locale = (
        str(
            _ctx_override(ctx, source=request.source, key="network_locale") or ctx.get("network_locale") or backend_config.get("locale") or default_locale()
        ).strip()
        or default_locale()
    )
    timezone_id = (
        str(
            _ctx_override(ctx, source=request.source, key="network_timezone_id")
            or ctx.get("network_timezone_id")
            or backend_config.get("timezone_id")
            or default_timezone()
        ).strip()
        or default_timezone()
    )

    browser_type = (
        str(_ctx_override(ctx, source=request.source, key="browser_type") or ctx.get("browser_type") or backend_config.get("browser_type") or "")
        .strip()
        .lower()
    )
    if not browser_type:
        browser_type = "chromium"
    browser_channel = (
        str(
            _ctx_override(ctx, source=request.source, key="browser_channel") or ctx.get("browser_channel") or backend_config.get("browser_channel") or ""
        ).strip()
        or None
    )
    raw_headless = _ctx_override(ctx, source=request.source, key="browser_headless")
    if raw_headless is None:
        raw_headless = ctx.get("browser_headless", backend_config.get("headless"))
    headless = _parse_optional_bool(raw_headless)
    width = _parse_optional_int(_ctx_override(ctx, source=request.source, key="browser_viewport_width"))
    height = _parse_optional_int(_ctx_override(ctx, source=request.source, key="browser_viewport_height"))
    viewport_cfg = dict(backend_config.get("viewport") or {})
    viewport = {
        "width": max(320, int(width or viewport_cfg.get("width") or 1366)),
        "height": max(320, int(height or viewport_cfg.get("height") or 768)),
    }

    fingerprint_override = str((request.metadata or {}).get("force_profile_fingerprint") or "").strip() or None
    host = (urlparse(request.url).hostname or "").strip().lower() or "site"
    fingerprint_parts = [
        str(request.source or "").strip().lower(),
        host,
        backend_name,
        user_agent or "",
        proxy or "",
        locale,
        timezone_id,
        browser_type,
        f"{viewport['width']}x{viewport['height']}",
    ]
    profile_fingerprint = fingerprint_override or hashlib.sha1("|".join(fingerprint_parts).encode("utf-8", errors="ignore")).hexdigest()[:16]
    profile_dir = session_profile_dir(f"{request.session_key or host}:{profile_fingerprint}", backend_name)

    controls = resolve_web_access_controls(ctx)
    timeout_s = max(1, int(round(float(request.timeout_ms or policy.timeout_ms or (controls["timeout_s"] * 1000)) / 1000.0)))
    config_overrides = {
        "user_data_dir": profile_dir,
        "user_agent": user_agent,
        "proxy": proxy,
        "locale": locale,
        "timezone_id": timezone_id,
        "browser_type": browser_type,
        "browser_channel": browser_channel,
        "viewport": viewport,
        "browser_executable_path": str(ctx.get("browser_executable_path") or backend_config.get("browser_executable_path") or "").strip() or None,
        "driver_executable_path": str(ctx.get("driver_executable_path") or backend_config.get("driver_executable_path") or "").strip() or None,
    }
    if headless is not None:
        config_overrides["headless"] = headless
    config_overrides = {key: value for key, value in config_overrides.items() if value is not None}
    return {
        "profile_fingerprint": profile_fingerprint,
        "profile_dir": profile_dir,
        "user_agent": user_agent,
        "proxy": proxy,
        "locale": locale,
        "timezone_id": timezone_id,
        "browser_type": browser_type,
        "browser_channel": browser_channel,
        "viewport": viewport,
        "viewport_key": f"{viewport['width']}x{viewport['height']}",
        "stealth_backend": backend_name,
        "timeout_s": timeout_s,
        "preheat_enabled": bool(controls["preheat_enabled"]),
        "preheat_interval_s": float(controls["preheat_interval_s"]),
        "config_overrides": config_overrides,
    }
