"""Search the subscription's encrypted explicit links."""

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceProvenance, SearchQuery, SourceOutcome
from services.media_workflows.search.normalizer import RESOURCE_SECRET_PURPOSE, ResourceNormalizer
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.secrets import SecretsStore


class ManualSource:
    def __init__(self, records: tuple[dict, ...], secrets: SecretsStore, normalizer: ResourceNormalizer, limit: int, *, manual_owner_ref: str):
        self.records = tuple(row for row in records if row.get("enabled", True))
        self.secrets = secrets
        self.normalizer = normalizer
        self.limit = limit
        self.manual_owner_ref = manual_owner_ref

    async def discover(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int) -> SourceOutcome:
        hits, errors = [], {}
        attempted = 0
        for row in self.records[: self.limit]:
            if wall_time_ms() >= deadline_ms:
                break
            attempted += 1
            source_id = row["source_id"]
            try:
                access = await self.secrets.get(
                    row["secret_ref"],
                    purpose=RESOURCE_SECRET_PURPOSE,
                    owner_ref=self.manual_owner_ref,
                    now_ms=wall_time_ms(),
                )
                hit = await self.normalizer.normalize(
                    access["url"],
                    row.get("title") or "",
                    access.get("password"),
                    query,
                    ResourceProvenance("manual", None, None, source_id, None, None),
                )
                hits.append(hit)
            except MediaWorkflowError as exc:
                errors[source_id] = exc.code
        clipped = attempted < len(self.records)
        status = "partial" if clipped or (hits and errors) else "failed" if errors else "success"
        return SourceOutcome("manual", status, tuple(hits), attempted, 0, clipped, next(iter(errors.values()), None), None, errors)
