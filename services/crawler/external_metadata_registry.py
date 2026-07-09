from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from services.crawler.external_metadata_config import ExternalMetadataConfig

UNSUPPORTED_EXTERNAL_META_PROVIDER = "UNSUPPORTED_EXTERNAL_META_PROVIDER"
DISABLED_EXTERNAL_META_PROVIDER = "DISABLED_EXTERNAL_META_PROVIDER"


class ExternalMetadataProviderError(RuntimeError):
    code: str

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class ExternalMetadataProviderRegistration:
    name: str
    fetcher: Callable[..., Any]


_PROVIDERS: dict[str, ExternalMetadataProviderRegistration] = {
    "avwiki": ExternalMetadataProviderRegistration(name="avwiki", fetcher=lambda number, provider="avwiki": _fetch_avwiki_metadata(number, provider)),
    "fc2": ExternalMetadataProviderRegistration(name="fc2", fetcher=lambda number, provider="fc2": _fetch_fc2_metadata(number, provider)),
    "javbus": ExternalMetadataProviderRegistration(name="javbus", fetcher=lambda number, provider="javbus": _fetch_javbus_metadata(number, provider)),
    "javdb": ExternalMetadataProviderRegistration(name="javdb", fetcher=lambda number, provider="javdb": _fetch_javdb_metadata(number, provider)),
}

ProviderCategory = Literal["normal", "fc2", "amateur", "uncensored", "unknown"]
_UNCENSORED_PREFIXES = (
    "HEYZO",
    "CARIB",
    "CARIBBEANCOM",
    "1PONDO",
    "TOKYOHOT",
    "PACOPACOMAMA",
)


@dataclass(frozen=True, slots=True)
class ProviderChainContext:
    number: str
    title: str = ""
    source: str = ""
    section: str = ""
    tags: tuple[str, ...] = ()


async def _fetch_javdb_metadata(number: str, provider: str = "javdb") -> Any:
    from services.crawler.external_metadata_providers import fetch_javdb_metadata

    return await fetch_javdb_metadata(number, provider)


async def _fetch_avwiki_metadata(number: str, provider: str = "avwiki") -> Any:
    from services.crawler.external_metadata_providers import fetch_avwiki_metadata

    return await fetch_avwiki_metadata(number, provider)


async def _fetch_javbus_metadata(number: str, provider: str = "javbus") -> Any:
    from services.crawler.external_metadata_providers import fetch_javbus_metadata

    return await fetch_javbus_metadata(number, provider)


async def _fetch_fc2_metadata(number: str, provider: str = "fc2") -> Any:
    from services.crawler.external_metadata_providers import fetch_fc2_metadata

    return await fetch_fc2_metadata(number, provider)


def normalize_provider_name(provider: Any) -> str:
    return str(provider or "javdb").strip().lower() or "javdb"


def registered_provider_names() -> tuple[str, ...]:
    return tuple(_PROVIDERS)


def is_registered_provider(provider: Any) -> bool:
    return normalize_provider_name(provider) in _PROVIDERS


def is_provider_enabled(provider: Any, config: ExternalMetadataConfig) -> bool:
    return normalize_provider_name(provider) in set(config.enabled_providers)


def ensure_provider_allowed(provider: Any, config: ExternalMetadataConfig | None = None) -> str:
    provider0 = normalize_provider_name(provider)
    if provider0 not in _PROVIDERS:
        raise ExternalMetadataProviderError(UNSUPPORTED_EXTERNAL_META_PROVIDER)
    if config is not None and provider0 not in set(config.enabled_providers):
        raise ExternalMetadataProviderError(DISABLED_EXTERNAL_META_PROVIDER)
    return provider0


def get_external_metadata_fetcher(provider: Any) -> Callable[..., Any]:
    provider0 = ensure_provider_allowed(provider, None)
    return _PROVIDERS[provider0].fetcher


def _context_text(ctx: ProviderChainContext) -> str:
    return " ".join([ctx.number, ctx.title, ctx.source, ctx.section, *ctx.tags]).lower()


def resolve_provider_category(ctx: ProviderChainContext) -> ProviderCategory:
    text = _context_text(ctx)
    number = str(ctx.number or "").strip().upper()
    compact = re.sub(r"[\s_-]+", "", number)
    if "fc2" in text or re.match(r"^FC2(?:PPV)?\d{3,}$", compact):
        return "fc2"
    if "无码" in text or "uncensored" in text:
        return "uncensored"
    if any(compact.startswith(prefix) for prefix in _UNCENSORED_PREFIXES):
        return "uncensored"
    if "素人" in text or "amateur" in text:
        return "amateur"
    if re.match(r"^[A-Z]{2,10}-?\d{2,6}$", number):
        return "normal"
    return "unknown"


def _looks_like_mgs_numeric_prefix(ctx: ProviderChainContext) -> bool:
    number = str(ctx.number or "").strip().upper()
    text = _context_text(ctx)
    return bool(re.match(r"^\d{2,4}[A-Z]{2,10}-?\d{2,6}$", number)) or "mgs" in text


def _filter_enabled(chain: tuple[str, ...], config: ExternalMetadataConfig) -> tuple[str, ...]:
    enabled = set(config.enabled_providers)
    out = tuple(provider for provider in chain if provider in enabled and provider in _PROVIDERS)
    if out:
        return out
    default_provider = normalize_provider_name(config.default_provider)
    if default_provider in enabled and default_provider in _PROVIDERS:
        return (default_provider,)
    for provider in config.enabled_providers:
        if provider in _PROVIDERS:
            return (provider,)
    return ("javdb",)


def chain_for_context(ctx: ProviderChainContext, config: ExternalMetadataConfig) -> tuple[str, ...]:
    category = resolve_provider_category(ctx)
    if category == "fc2":
        return _filter_enabled(("fc2", "javdb"), config)
    if _looks_like_mgs_numeric_prefix(ctx):
        return _filter_enabled(("avwiki", "javbus", "javdb"), config)
    if category == "normal":
        return _filter_enabled(("javbus", "javdb"), config)
    if category in {"amateur", "uncensored"}:
        return _filter_enabled(("javdb",), config)
    # unknown（含以数字开头的 MGS/素人番号如 336KNB-409）：优先无盾的 javbus，再回落 javdb。
    return _filter_enabled(("javbus", "javdb"), config)
