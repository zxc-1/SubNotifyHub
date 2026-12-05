"""Bounded provider overrides shared by Telegram discovery and forwarding."""

from functools import lru_cache
from urllib.parse import urlsplit

from pydantic_core import SchemaValidator, core_schema

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.provider_registry import connection_provider_id, provider_for_host


@lru_cache(maxsize=128)
def cloud_pattern(expression: str):
    return SchemaValidator(core_schema.str_schema(pattern=expression, regex_engine="rust-regex"))


def matches_cloud_pattern(url: str, patterns: dict[str, str]) -> bool:
    if not patterns:
        return True
    host = (urlsplit(url).hostname or "").lower()
    if host in {"115.com", "www.115.com", "share.115.com", "115cdn.com", "www.115cdn.com", "anxia.com", "www.anxia.com"}:
        provider = "pan115"
    else:
        try:
            provider = connection_provider_id(provider_for_host(host))
        except NetdiskRapidError:
            return True
    expression = patterns.get(provider)
    return expression is None or cloud_pattern(expression).isinstance_python(url)
