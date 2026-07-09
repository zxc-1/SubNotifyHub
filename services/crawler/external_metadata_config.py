from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

DEFAULT_EXTERNAL_METADATA_PROVIDER = "javdb"
# 默认启用 javbus/fc2/javdb 三家：javdb 站点常被 Cloudflare 挡（403），
# 必须默认带上无盾的 javbus（及 fc2 番号专用源）作为兜底，否则 _filter_enabled
# 会把它们过滤掉，链路塌成 ("javdb",) → 永远 403。
DEFAULT_EXTERNAL_METADATA_ENABLED_PROVIDERS = ("avwiki", "javbus", "fc2", DEFAULT_EXTERNAL_METADATA_PROVIDER)
DEFAULT_EXTERNAL_METADATA_TTL_SECONDS = 7 * 24 * 3600
DEFAULT_EXTERNAL_METADATA_FAILURE_COOLDOWN_SECONDS = 12 * 3600
DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_WINDOW_SECONDS = 300
DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_MAX_REQUESTS = 10

MIN_EXTERNAL_METADATA_TTL_SECONDS = 3600
MAX_EXTERNAL_METADATA_TTL_SECONDS = 2_592_000
MIN_EXTERNAL_METADATA_FAILURE_COOLDOWN_SECONDS = 300
MAX_EXTERNAL_METADATA_FAILURE_COOLDOWN_SECONDS = 604_800
MIN_EXTERNAL_METADATA_RATE_LIMIT_WINDOW_SECONDS = 60
MAX_EXTERNAL_METADATA_RATE_LIMIT_WINDOW_SECONDS = 3600
MIN_EXTERNAL_METADATA_RATE_LIMIT_MAX_REQUESTS = 1
MAX_EXTERNAL_METADATA_RATE_LIMIT_MAX_REQUESTS = 100


@dataclass(frozen=True, slots=True)
class ExternalMetadataConfig:
    enabled: bool = True
    default_provider: str = DEFAULT_EXTERNAL_METADATA_PROVIDER
    enabled_providers: tuple[str, ...] = DEFAULT_EXTERNAL_METADATA_ENABLED_PROVIDERS
    ttl_seconds: int = DEFAULT_EXTERNAL_METADATA_TTL_SECONDS
    failure_cooldown_seconds: int = DEFAULT_EXTERNAL_METADATA_FAILURE_COOLDOWN_SECONDS
    rate_limit_window_seconds: int = DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_WINDOW_SECONDS
    rate_limit_max_requests: int = DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_MAX_REQUESTS

    def __post_init__(self) -> None:
        known = tuple(dict.fromkeys(_normalize_provider_name(p) for p in self.enabled_providers if _normalize_provider_name(p)))
        if not known:
            known = DEFAULT_EXTERNAL_METADATA_ENABLED_PROVIDERS
        default_provider = _normalize_provider_name(self.default_provider) or DEFAULT_EXTERNAL_METADATA_PROVIDER
        if default_provider not in known:
            default_provider = DEFAULT_EXTERNAL_METADATA_PROVIDER if DEFAULT_EXTERNAL_METADATA_PROVIDER in known else known[0]
        object.__setattr__(self, "default_provider", default_provider)
        object.__setattr__(self, "enabled_providers", known)
        object.__setattr__(
            self,
            "ttl_seconds",
            _clamp_int(self.ttl_seconds, DEFAULT_EXTERNAL_METADATA_TTL_SECONDS, MIN_EXTERNAL_METADATA_TTL_SECONDS, MAX_EXTERNAL_METADATA_TTL_SECONDS),
        )
        object.__setattr__(
            self,
            "failure_cooldown_seconds",
            _clamp_int(
                self.failure_cooldown_seconds,
                DEFAULT_EXTERNAL_METADATA_FAILURE_COOLDOWN_SECONDS,
                MIN_EXTERNAL_METADATA_FAILURE_COOLDOWN_SECONDS,
                MAX_EXTERNAL_METADATA_FAILURE_COOLDOWN_SECONDS,
            ),
        )
        object.__setattr__(
            self,
            "rate_limit_window_seconds",
            _clamp_int(
                self.rate_limit_window_seconds,
                DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_WINDOW_SECONDS,
                MIN_EXTERNAL_METADATA_RATE_LIMIT_WINDOW_SECONDS,
                MAX_EXTERNAL_METADATA_RATE_LIMIT_WINDOW_SECONDS,
            ),
        )
        object.__setattr__(
            self,
            "rate_limit_max_requests",
            _clamp_int(
                self.rate_limit_max_requests,
                DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_MAX_REQUESTS,
                MIN_EXTERNAL_METADATA_RATE_LIMIT_MAX_REQUESTS,
                MAX_EXTERNAL_METADATA_RATE_LIMIT_MAX_REQUESTS,
            ),
        )


def _normalize_provider_name(value: Any) -> str:
    return str(value or "").strip().lower()


def _coerce_bool(value: Any, *, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if not text:
        return default
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    return bool(value)


def _clamp_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(maximum, parsed))


def _known_provider_set(known_providers: Sequence[str] | None) -> set[str]:
    known = {_normalize_provider_name(p) for p in (known_providers or DEFAULT_EXTERNAL_METADATA_ENABLED_PROVIDERS)}
    known.discard("")
    return known or {DEFAULT_EXTERNAL_METADATA_PROVIDER}


def _normalize_enabled_providers(value: Any, *, known_providers: Sequence[str] | None) -> tuple[str, ...]:
    known = _known_provider_set(known_providers)
    raw = value if isinstance(value, list | tuple | set) else []
    out: list[str] = []
    for item in raw:
        provider = _normalize_provider_name(item)
        if provider and provider in known and provider not in out:
            out.append(provider)
    if not out:
        # 未配置时回落到完整默认启用列表（与已知 provider 求交、保持顺序），
        # 而非只留 javdb——否则无盾的 javbus 兜底永远进不了链路。
        out = [p for p in DEFAULT_EXTERNAL_METADATA_ENABLED_PROVIDERS if p in known]
        if not out:
            out = [DEFAULT_EXTERNAL_METADATA_PROVIDER if DEFAULT_EXTERNAL_METADATA_PROVIDER in known else sorted(known)[0]]
    return tuple(out)


def _is_legacy_javdb_only_default_storage(raw: dict[str, Any], enabled_providers: tuple[str, ...]) -> bool:
    if enabled_providers != (DEFAULT_EXTERNAL_METADATA_PROVIDER,):
        return False
    if _normalize_provider_name(raw.get("default_provider")) != DEFAULT_EXTERNAL_METADATA_PROVIDER:
        return False
    if not _coerce_bool(raw.get("enabled"), default=True):
        return False
    expected_ints = {
        "ttl_seconds": DEFAULT_EXTERNAL_METADATA_TTL_SECONDS,
        "failure_cooldown_seconds": DEFAULT_EXTERNAL_METADATA_FAILURE_COOLDOWN_SECONDS,
        "rate_limit_window_seconds": DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_WINDOW_SECONDS,
        "rate_limit_max_requests": DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_MAX_REQUESTS,
    }
    for key, expected in expected_ints.items():
        try:
            value = int(raw[key])
        except (KeyError, TypeError, ValueError):
            return False
        if value != expected:
            return False
    return True


def external_metadata_config_from_storage(data: dict[str, Any] | None, *, known_providers: Sequence[str] | None = None) -> ExternalMetadataConfig:
    raw = dict((data or {}).get("external_metadata") or {})
    enabled_providers = _normalize_enabled_providers(raw.get("enabled_providers"), known_providers=known_providers)
    if _is_legacy_javdb_only_default_storage(raw, enabled_providers):
        enabled_providers = _normalize_enabled_providers([], known_providers=known_providers)
    default_provider = _normalize_provider_name(raw.get("default_provider")) or DEFAULT_EXTERNAL_METADATA_PROVIDER
    if default_provider not in enabled_providers:
        default_provider = DEFAULT_EXTERNAL_METADATA_PROVIDER if DEFAULT_EXTERNAL_METADATA_PROVIDER in enabled_providers else enabled_providers[0]
    return ExternalMetadataConfig(
        enabled=_coerce_bool(raw.get("enabled"), default=True),
        default_provider=default_provider,
        enabled_providers=enabled_providers,
        ttl_seconds=raw.get("ttl_seconds", DEFAULT_EXTERNAL_METADATA_TTL_SECONDS),
        failure_cooldown_seconds=raw.get("failure_cooldown_seconds", DEFAULT_EXTERNAL_METADATA_FAILURE_COOLDOWN_SECONDS),
        rate_limit_window_seconds=raw.get("rate_limit_window_seconds", DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_WINDOW_SECONDS),
        rate_limit_max_requests=raw.get("rate_limit_max_requests", DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_MAX_REQUESTS),
    )


def external_metadata_config_from_api(value: Any, *, known_providers: Sequence[str] | None = None) -> ExternalMetadataConfig:
    raw = dict(value or {}) if isinstance(value, dict) else {}
    enabled_providers = _normalize_enabled_providers(raw.get("enabledProviders"), known_providers=known_providers)
    default_provider = _normalize_provider_name(raw.get("defaultProvider")) or DEFAULT_EXTERNAL_METADATA_PROVIDER
    if default_provider not in enabled_providers:
        default_provider = DEFAULT_EXTERNAL_METADATA_PROVIDER if DEFAULT_EXTERNAL_METADATA_PROVIDER in enabled_providers else enabled_providers[0]
    return ExternalMetadataConfig(
        enabled=_coerce_bool(raw.get("enabled"), default=True),
        default_provider=default_provider,
        enabled_providers=enabled_providers,
        ttl_seconds=raw.get("ttlSeconds", DEFAULT_EXTERNAL_METADATA_TTL_SECONDS),
        failure_cooldown_seconds=raw.get("failureCooldownSeconds", DEFAULT_EXTERNAL_METADATA_FAILURE_COOLDOWN_SECONDS),
        rate_limit_window_seconds=raw.get("rateLimitWindowSeconds", DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_WINDOW_SECONDS),
        rate_limit_max_requests=raw.get("rateLimitMaxRequests", DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_MAX_REQUESTS),
    )


def external_metadata_config_to_api(config: ExternalMetadataConfig) -> dict[str, Any]:
    return {
        "enabled": bool(config.enabled),
        "defaultProvider": config.default_provider,
        "enabledProviders": list(config.enabled_providers),
        "ttlSeconds": config.ttl_seconds,
        "failureCooldownSeconds": config.failure_cooldown_seconds,
        "rateLimitWindowSeconds": config.rate_limit_window_seconds,
        "rateLimitMaxRequests": config.rate_limit_max_requests,
    }


def external_metadata_config_to_storage(config: ExternalMetadataConfig) -> dict[str, Any]:
    return {
        "enabled": bool(config.enabled),
        "default_provider": config.default_provider,
        "enabled_providers": list(config.enabled_providers),
        "ttl_seconds": config.ttl_seconds,
        "failure_cooldown_seconds": config.failure_cooldown_seconds,
        "rate_limit_window_seconds": config.rate_limit_window_seconds,
        "rate_limit_max_requests": config.rate_limit_max_requests,
    }


class InMemoryExternalMetadataRateLimiter:
    """进程内 provider 限流器。

    首版成立前提：单容器、APP_ROLE=all、uvicorn --workers 1，且每个 Python
    进程只使用同一个 limiter 实例；多 worker / 多副本必须迁移到 DB/KV。
    """

    def __init__(self, *, monotonic: Callable[[], float] | None = None) -> None:
        self._monotonic = monotonic or time.monotonic
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def check_and_record(self, provider: str, *, window_seconds: int, max_requests: int) -> bool:
        provider0 = _normalize_provider_name(provider) or DEFAULT_EXTERNAL_METADATA_PROVIDER
        now = float(self._monotonic())
        window = max(1, int(window_seconds or DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_WINDOW_SECONDS))
        limit = max(1, int(max_requests or DEFAULT_EXTERNAL_METADATA_RATE_LIMIT_MAX_REQUESTS))
        with self._lock:
            events = self._events[provider0]
            cutoff = now - window
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= limit:
                return False
            events.append(now)
            return True
