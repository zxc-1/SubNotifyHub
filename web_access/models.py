from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

Mode = str

ALLOWED_RUNTIME_HINT_KEYS = {
    "wait_strategy",
    "post_load_delay_ms",
    "resource_policy",
    "selector_timeout_ms",
    "follow_redirect_budget",
    "wait_until",
    "settle_ms",
    "challenge_wait_ms",
    "wait_selector_timeout_ms",
    "pass_check_attempts",
    "challenge_retry_interval_ms",
    "challenge_max_verify_clicks",
    "challenge_click_verify",
    "challenge_reload_on_clearance",
    "challenge_verify_tabs",
    "challenge_verify_max_tabs",
    "use_network_user_agent",
}

ALLOWED_CACHE_SCOPES = {"request", "public"}


@dataclass(slots=True)
class PageRequest:
    source: str
    url: str
    purpose: str
    referer: str | None = None
    session_key: str | None = None
    wait_selector: str | None = None
    force_mode: Mode | None = None
    timeout_ms: int | None = None
    allow_cache: bool = True
    require_visible_text: bool = False
    extra_headers: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    runtime_hints: dict[str, Any] = field(default_factory=dict)
    stealth_backend: str | None = None


@dataclass(slots=True)
class AccessPolicy:
    name: str
    primary_mode: Mode
    allow_stealth_fallback: bool
    timeout_ms: int
    use_session: bool = True
    session_required: bool = False
    cache_ttl_sec: int = 0
    cache_policy: str = "policy"
    cache_scope: str = "request"
    cache_failure_ttl_sec: int = 0
    stealth_backend: str = "undetected_chromedriver"
    allowed_stealth_backends: tuple[str, ...] = ("undetected_chromedriver", "cloakbrowser")
    stealth_configs: dict[str, dict[str, Any]] = field(default_factory=dict)
    default_wait_selector: str | None = None
    default_require_visible_text: bool = False
    default_runtime_hints: dict[str, Any] = field(default_factory=dict)
    owner: str | None = None
    notes: str | None = None
    circuit_breaker_threshold: int = 3
    circuit_breaker_cooldown_sec: int = 120


@dataclass(slots=True)
class PageSnapshot:
    ok: bool
    url: str
    final_url: str | None
    mode: Mode
    status: int | None
    html: str | None
    text: str | None
    title: str | None
    metadata: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    page_state: str = "unknown"

    def with_error(self, message: str) -> "PageSnapshot":
        self.ok = False
        self.errors.append(message)
        return self


@dataclass(slots=True)
class AssetRequest:
    source: str
    url: str
    purpose: str
    referer: str | None = None
    session_key: str | None = None
    force_mode: Mode | None = None
    timeout_ms: int | None = None
    prefer_session: bool = False
    extra_headers: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    stealth_backend: str | None = None


@dataclass(slots=True)
class AssetSnapshot:
    ok: bool
    mode: Mode
    status: int | None
    content_type: str | None
    body: bytes | None
    final_url: str | None
    metadata: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
