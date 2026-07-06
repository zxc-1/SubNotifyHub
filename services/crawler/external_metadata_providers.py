from __future__ import annotations

from typing import Protocol

from services.crawler.external_metadata import ExternalMetadata


class ExternalMetadataProvider(Protocol):
    async def __call__(self, number: str, provider: str = "javdb") -> ExternalMetadata: ...


async def fetch_javdb_metadata(number: str, provider: str = "javdb") -> ExternalMetadata:
    raise RuntimeError(f"{provider} provider is not configured")
