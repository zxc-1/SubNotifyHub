"""Resource resolution with a caller-provided unlock budget."""

from typing import Protocol

from domain.media_workflows.search import ResourceHit


class ResourceAccessPort(Protocol):
    async def resolve(self, hit: ResourceHit, operation_key: str, max_points: int) -> ResourceHit: ...
