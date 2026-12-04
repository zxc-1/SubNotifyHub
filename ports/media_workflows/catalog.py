"""Read-only lookup of the file identity behind a managed artifact."""

from typing import Protocol

from domain.media_workflows.library import CloudEntry


class ArtifactCatalogPort(Protocol):
    async def resolve_artifact(self, artifact_id: str, *, absolute_path: str | None = None) -> CloudEntry | None: ...
