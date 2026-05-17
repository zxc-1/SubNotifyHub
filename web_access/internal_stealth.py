from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

from core.runtime_env import get_debug_root

from .constants import DEFAULT_POST_CHALLENGE_WAIT_MS, DEFAULT_SETTLE_DELAY_MS

_INTERNAL_STRATEGIES = [
    "coherent_accept_language",
    "timezone_locale_alignment",
    "persistent_session_context",
    "challenge_aware_settle",
    "light_humanize_defaults",
    "reduced_leakage_defaults",
]


def _normalize_locale(raw: str | None) -> str:
    value = raw or os.getenv("WEB_ACCESS_LOCALE") or os.getenv("LANG") or "en_US.UTF-8"
    value = value.split(".", 1)[0].split("@", 1)[0].strip() or "en_US"
    return value.replace("_", "-")


def default_locale() -> str:
    return _normalize_locale(None)


def default_timezone() -> str:
    return (os.getenv("WEB_ACCESS_TIMEZONE") or os.getenv("TZ") or "UTC").strip() or "UTC"


def default_accept_language(locale: str | None = None) -> str:
    primary = _normalize_locale(locale)
    base = primary.split("-", 1)[0]
    if base == primary:
        return f"{base},{base};q=0.9,en;q=0.5"
    return f"{primary},{base};q=0.9,en;q=0.5"


def resolved_proxy(explicit: str | None = None) -> str | None:
    value = explicit or os.getenv("WEB_ACCESS_PROXY")
    return value.strip() if isinstance(value, str) and value.strip() else None


def session_profile_dir(session_key: str, backend_name: str) -> str:
    root = Path(os.getenv("WEB_ACCESS_SESSION_ROOT") or str(get_debug_root() / "web_access_sessions"))
    digest = hashlib.sha256(session_key.encode("utf-8")).hexdigest()[:16]
    path = root / backend_name / digest
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def debug_artifact_dir() -> str | None:
    raw = os.getenv("WEB_ACCESS_DEBUG_ARTIFACT_DIR") or os.getenv("WEB_ACCESS_DEBUG_SCREENSHOT_DIR")
    if not raw:
        return None
    path = Path(raw)
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def artifact_path(kind: str, backend_name: str, session_key: str | None = None) -> str | None:
    base = debug_artifact_dir()
    if not base:
        return None
    digest_src = f"{backend_name}:{session_key or 'anon'}:{kind}"
    digest = hashlib.sha256(digest_src.encode("utf-8", errors="ignore")).hexdigest()[:12]
    return str(Path(base) / f"{backend_name}_{kind}_{digest}.png")


def merge_headers(headers: dict[str, str] | None, locale: str | None = None) -> dict[str, str]:
    merged = dict(headers or {})
    merged.setdefault("Accept-Language", default_accept_language(locale))
    merged.setdefault("DNT", "1")
    merged.setdefault("Upgrade-Insecure-Requests", "1")
    return merged


def apply_internal_stealth_defaults(
    backend_name: str,
    session_key: str | None,
    config: dict[str, Any] | None,
    headers: dict[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, str], list[str]]:
    cfg = dict(config or {})
    locale = cfg.setdefault("locale", default_locale())
    cfg.setdefault("timezone_id", default_timezone())
    cfg.setdefault("wait_until", "domcontentloaded")
    cfg.setdefault("network_idle", True)
    cfg.setdefault("settle_delay_ms", DEFAULT_SETTLE_DELAY_MS)
    cfg.setdefault("post_challenge_wait_ms", DEFAULT_POST_CHALLENGE_WAIT_MS)

    proxy = resolved_proxy(str(cfg.get("proxy") or "").strip() or None)
    if proxy:
        cfg.setdefault("proxy", proxy)

    if session_key:
        cfg.setdefault("persistent_context", True)
        cfg.setdefault("user_data_dir", session_profile_dir(session_key, backend_name))

    if backend_name == "cloakbrowser":
        cfg.setdefault("headless", True)
    elif backend_name == "undetected_chromedriver":
        cfg.setdefault("headless", True)

    merged_headers = merge_headers(headers, locale)
    return cfg, merged_headers, list(_INTERNAL_STRATEGIES)
