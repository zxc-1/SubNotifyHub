from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager


class ProviderExecutionGate:
    def __init__(self, capacities: Mapping[str, int] | None = None) -> None:
        self._semaphores = {provider: asyncio.Semaphore(max(1, int(capacity))) for provider, capacity in (capacities or {}).items()}

    @asynccontextmanager
    async def hold(self, provider: str) -> AsyncIterator[None]:
        semaphore = self._semaphores.get(str(provider or "").strip())
        if semaphore is None:
            yield
            return
        async with semaphore:
            yield
