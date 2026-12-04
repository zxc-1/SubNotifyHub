from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from core.bool_flags import parse_bool_flag

_DELIVER_115_FLAG = "CRAWLER_DELIVER_115_ENABLED"
_COOKIE_KEY = "CLOUD115_COOKIE"


def resolve_115_delivery_enabled(*, explicit_value: Any, cookie_configured: bool) -> bool:
    """Return the one effective 115 delivery switch used by API and workers.

    A non-empty explicit switch is authoritative, but enabling a provider that
    has no cookie would only make the UI claim a target that the worker cannot
    submit to.  With no explicit switch, a configured cookie is the opt-in.
    """

    raw = "" if explicit_value is None else str(explicit_value).strip()
    if raw:
        return parse_bool_flag(raw, default=False) and bool(cookie_configured)
    return bool(cookie_configured)


def resolve_default_provider(config: Mapping[str, Any]) -> str | None:
    """Select the configured default only from providers that are enabled."""

    defaults = dict(config.get("deliver_defaults") or {})
    requested = str(defaults.get("target") or defaults.get("default_target") or "").strip().lower()
    d115 = dict(config.get("deliver_115") or {})
    cd2 = dict(config.get("deliver_cd2") or {})
    d115_enabled = parse_bool_flag(d115.get("enabled"), default=False)
    cd2_enabled = parse_bool_flag(cd2.get("enabled"), default=False)

    if requested == "115":
        if d115_enabled:
            return "115"
        if cd2_enabled:
            return "cd2"
        return None
    if requested == "cd2":
        if cd2_enabled:
            return "cd2"
        if d115_enabled:
            return "115"
        return None

    if d115_enabled:
        return "115"
    if cd2_enabled:
        return "cd2"
    return None


def _dotenv_values() -> Mapping[str, str]:
    try:
        from core.runtime_env import get_env_path
        from core.storage.fs import load_env_file

        return load_env_file(get_env_path())
    except (AttributeError, OSError, RuntimeError, TypeError, UnicodeError, ValueError):
        return {}


def _dotenv_file_exists() -> bool:
    try:
        from core.runtime_env import get_env_path

        return get_env_path().exists()
    except (AttributeError, OSError, RuntimeError, TypeError, UnicodeError, ValueError):
        return False


def _configured_value(key: str, dotenv: Mapping[str, str]) -> str:
    process_value = str(os.environ.get(key, "") or "").strip()
    if process_value:
        return process_value
    return str(dotenv.get(key, "") or "").strip()


def _usable_secret(key: str, value: str) -> str:
    """Cookie 可能是加密保存的：解不开（密钥丢了）就和 Settings 一样按没配置，不能显示能投递。"""
    from core.env_secrets import open_env_values

    return str(open_env_values({key: value}, keep_unreadable=False).get(key) or "").strip()


def read_115_delivery_state() -> tuple[str | None, bool]:
    """Read explicit 115 enablement and cookie presence without exposing secrets."""

    dotenv = _dotenv_values()
    explicit = _configured_value(_DELIVER_115_FLAG, dotenv) or None
    cookie = _usable_secret(_COOKIE_KEY, _configured_value(_COOKIE_KEY, dotenv))
    if not cookie and not dotenv and not _dotenv_file_exists():
        # Tests and request-scoped settings may inject a Settings object rather
        # than writing a dotenv file; use it only as a final presence check.
        try:
            from settings.runtime import get_settings

            cookie = str(getattr(get_settings(), _COOKIE_KEY, "") or "").strip()
        except (AttributeError, OSError, RuntimeError, TypeError, UnicodeError, ValueError):
            cookie = ""
    return explicit, bool(cookie)


__all__ = ["read_115_delivery_state", "resolve_115_delivery_enabled", "resolve_default_provider"]
