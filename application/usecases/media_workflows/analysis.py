"""Admin analysis commands, selection mutations and catalog views."""

from dataclasses import asdict
from uuid import uuid4

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.library.corrections import correction_identity
from services.media_workflows.library.matcher import Catalog
from services.media_workflows.stores.analysis import AnalysisStore
from services.media_workflows.stores.events import EventStore
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore


def public_match(item: dict) -> dict:
    metadata = {key: value for key, value in item["metadata"].items() if key != "pickcode"}
    return {**item, "metadata": metadata}


class AnalysisCommands:
    def __init__(self, store: AnalysisStore, catalog: Catalog, jobs: JobStore, requests: IdempotencyStore, events: EventStore) -> None:
        self.store = store
        self.catalog = catalog
        self.jobs = jobs
        self.requests = requests
        self.events = events

    async def create(self, context: CommandContext, key: str, body: dict) -> tuple[int, dict]:
        async def command(tx):
            await self.store.snapshot(body["snapshot_id"], tx=tx)
            revision = await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1")
            job = await self.jobs.create_in(
                tx,
                JobCommand(
                    "library.analyze",
                    body["snapshot_id"],
                    uuid4().hex,
                    body,
                    revision[0],
                    LIBRARY_OWNER,
                    context,
                ),
            )
            return 202, asdict(job)

        return await self.requests.execute(context.actor_key, "library.analyze", key, body, command)

    async def list_files(self, analysis_id: str, *, filters: dict, cursor: str | None, limit: int) -> dict:
        page = await self.store.list_files(analysis_id, filters=filters, cursor=cursor, limit=limit)
        return {**page, "items": [public_match(item) for item in page["items"]]}

    async def confirm(self, context: CommandContext, key: str, analysis_id: str, expected_revision: int) -> tuple[int, dict]:
        async def command(tx):
            result = await self.store.confirm_in(tx, analysis_id, expected_revision)
            await self._update_event(tx, context, expected_revision, "confirmed")
            return 200, result

        body = {"analysis_id": analysis_id, "expected_revision": expected_revision}
        return await self.requests.execute(context.actor_key, "analysis.confirm", key, body, command)

    async def correct(
        self,
        context: CommandContext,
        key: str,
        analysis_id: str,
        body: dict,
        *,
        match_id: str | None = None,
    ) -> tuple[int, dict]:
        if not key.strip() or len(key) > 256:
            raise MediaWorkflowError("VALIDATION_ERROR", "命令必须包含有效的 Idempotency-Key")
        operation = "analysis.correct_one" if match_id is not None else "analysis.correct_many"
        replay = await self.store.db.fetchone(
            "SELECT 1 FROM mw_idempotency WHERE actor_key=? AND operation=? AND request_key=?",
            (context.actor_key, operation, key),
        )
        identity = None if replay else await self._identity(body)

        async def command(tx):
            options = {"decision": body["decision"], "canonical": identity, "episodes": body["episodes"]}
            if match_id is not None:
                result = public_match(await self.store.correct_one_in(tx, analysis_id, match_id, body["expected_revision"], **options))
                revision = result["analysis_revision"]
            else:
                result = await self.store.correct_in(tx, analysis_id, body["expected_revision"], body["selection"], episode_map=body["episode_map"], **options)
                result["items"] = [public_match(item) for item in result["items"]]
                revision = result["revision"]
            await self._update_event(tx, context, revision, "corrected")
            return 200, result

        return await self.requests.execute(context.actor_key, operation, key, {"analysis_id": analysis_id, "match_id": match_id, **body}, command)

    async def _identity(self, body: dict) -> dict | None:
        return await correction_identity(self.catalog, body)

    async def _update_event(self, tx, context: CommandContext, revision: int, state: str) -> None:
        await self.events.append_in(tx, "analysis.updated", context=context, owner_key=LIBRARY_OWNER, payload={"revision": revision, "state": state})
