"""Job-scoped discovery evidence for resuming an interrupted search."""

import asyncio
from dataclasses import asdict, replace
from datetime import datetime

from pydantic import TypeAdapter, ValidationError

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceHit, SearchQuery, SourceOutcome
from ports.media_workflows.search import SearchPosition, SearchStream
from services.media_workflows.search.coordinator import SourceHits
from services.media_workflows.search.normalizer import with_candidate_policy
from services.media_workflows.search.policy import DISCOVERY_REJECTION
from services.media_workflows.search.results import source_outcome_view
from services.media_workflows.search.selector import CandidatePolicy

_QUERY = TypeAdapter(SearchQuery)
_OUTCOME = TypeAdapter(SourceOutcome)
_HIT = TypeAdapter(ResourceHit)
_STREAMS = TypeAdapter(dict[int, SearchStream])
_PURPOSE = "share_access"
_SEASON_KEYWORD_PLAN_VERSION = 2


class SearchCheckpoints:
    def __init__(self, execution, db, secrets, config):
        self.execution = execution
        self.db = db
        self.secrets = secrets
        self.config = config
        self.steps = {row["key"]: row["checkpoint"] for row in execution.job["steps"]}

    def _key(self, name: str) -> str:
        attempt = self.execution.claim.attempt_no
        return name if attempt == 1 else f"{name}.{attempt}"

    def _owner(self, key: str) -> str:
        return f"search:{self.execution.claim.job_id}:{key}"

    async def _save(self, key: str, public: dict, private: dict, *, running: bool = False) -> None:
        now = self.execution.store.clock()
        async with self.db.transaction() as tx:
            ref = await self.secrets.put(
                private,
                purpose=_PURPOSE,
                owner_ref=self._owner(key),
                created_at_ms=now,
                expires_at_ms=now + self.config.retention.job_days * 86_400_000,
                tx=tx,
            )
            payload = {**public, "state": "running" if running else "confirmed", "page_ref" if running else "evidence_ref": ref}
            await self.execution.store.checkpoint_in(tx, self.execution.claim, key, payload)
            if prior := self.steps.get(key, {}).get("page_ref"):
                # Only the mutable, job-owned cursor envelope is replaced. Resource access references have separate owners.
                await tx.execute("DELETE FROM mw_secrets WHERE secret_ref=? AND purpose=? AND owner_ref=?", (prior, _PURPOSE, self._owner(key)))
        self.steps[key] = payload

    async def _load(self, key: str, ref: str) -> dict:
        return await self.secrets.get(ref, purpose=_PURPOSE, owner_ref=self._owner(key), now_ms=self.execution.store.clock())

    async def query(self, query: SearchQuery, enrich, now) -> tuple[SearchQuery, int]:
        key = self._key("search_query")
        if step := self.steps.get(key):
            frozen = await self._load(key, step["evidence_ref"])
            return _QUERY.validate_python(frozen["query"]), frozen["deadline_ms"]
        deadline = now() + self.config.search.budget_seconds * 1000
        first_query = next((name for name in self.steps if name == "search_query" or name.startswith("search_query.")), None)
        if first_query:
            frozen = await self._load(first_query, self.steps[first_query]["evidence_ref"])
            query = _QUERY.validate_python(frozen["query"])
        elif enrich is not None:
            query = await enrich(query)
        if len(_QUERY.dump_json(query)) > self.config.search.max_result_bytes:
            raise MediaWorkflowError("SEARCH_RESULT_BUDGET_EXCEEDED", "Search query exceeds the checkpoint budget")
        await self._save(key, {}, {"query": asdict(query), "deadline_ms": deadline})
        return query, deadline

    async def restore(self, rank: int, source_id: str) -> SourceOutcome | None:
        base = f"source.{rank}"
        key = self._key(base)
        step = self.steps.get(key)
        if step is None and self.execution.claim.attempt_no > 1:
            for previous in reversed(self.steps):
                if previous != base and not previous.startswith(base + "."):
                    continue
                candidate = self.steps[previous]
                outcome = candidate.get("outcome", {})
                if (
                    candidate.get("state") == "confirmed"
                    and outcome.get("status") == "success"
                    and not outcome.get("truncated")
                    and (candidate.get("evidence_ref") or not outcome.get("hits_count"))
                ):
                    key, step = previous, candidate
                    break
        if step is None or step.get("state") != "confirmed":
            return None
        if step.get("source_id") != source_id:
            raise MediaWorkflowError("SEARCH_CHECKPOINT_INVALID", "Source checkpoint does not match the frozen search plan")
        if ref := step.get("evidence_ref"):
            try:
                restored = _OUTCOME.validate_python(await self._load(key, ref))
            except (ValidationError, MediaWorkflowError):
                raise MediaWorkflowError("SEARCH_CHECKPOINT_UNAVAILABLE", "Confirmed source evidence could not be read") from None
            if restored.source_id != source_id:
                raise MediaWorkflowError("SEARCH_CHECKPOINT_INVALID", "Confirmed source identity does not match")
            return restored

        # Older jobs only retained public counts. An empty source is recoverable but a positive count cannot recreate its hits.
        old = step["outcome"]
        missing = bool(old["hits_count"])
        retry = old.get("retry_at")
        return SourceOutcome(
            source_id,
            "partial" if missing else old["status"],
            (),
            old["requests"],
            old["pages"],
            missing or old["truncated"],
            "SEARCH_CHECKPOINT_INCOMPLETE" if missing else old.get("error_code"),
            int(datetime.fromisoformat(retry).timestamp() * 1000) if retry else None,
            old.get("channel_errors", {}),
            old.get("user_entry_url"),
        )

    async def begin(self, rank: int, source_id: str, deadline_ms: int) -> int:
        key = self._key(f"source.{rank}")
        if existing := self.steps.get(key):
            if existing.get("source_id") != source_id:
                raise MediaWorkflowError("SEARCH_CHECKPOINT_INVALID", "Interrupted source does not match the frozen search plan")
            return min(deadline_ms, existing.get("deadline_ms", deadline_ms))
        step = {"state": "running", "source_id": source_id, "deadline_ms": deadline_ms}
        await self.execution.store.checkpoint(self.execution.claim, key, step)
        self.steps[key] = step
        return deadline_ms

    async def pages(self, rank: int, source_id: str, query: SearchQuery, candidate_policy: CandidatePolicy | None = None):
        key = self._key(f"source.{rank}")
        step = self.steps.get(key, {})
        streams = {}
        if ref := step.get("page_ref"):
            try:
                streams = _STREAMS.validate_python(await self._load(key, ref))
            except (ValidationError, MediaWorkflowError):
                raise MediaWorkflowError("SEARCH_CHECKPOINT_UNAVAILABLE", "Interrupted page evidence could not be read") from None
            if step.get("source_id") != source_id or any(stream.outcome.source_id != source_id for stream in streams.values()):
                raise MediaWorkflowError("SEARCH_CHECKPOINT_INVALID", "Page checkpoint does not match the source")
            if candidate_policy is not None:
                for index, stream in streams.items():
                    outcome = replace(stream.outcome, hits=tuple(with_candidate_policy(hit, query, candidate_policy) for hit in stream.outcome.hits))
                    streams[index] = replace(stream, outcome=outcome)
        return JobPageProgress(self, key, source_id, query, streams)

    async def finish(self, rank: int, outcome: SourceOutcome, enable_rapid: bool) -> SourceOutcome:
        key = self._key(f"source.{rank}")
        attempted = self.steps.get(key, {}).get("requests_dispatched", 0)
        outcome = replace(outcome, requests=max(outcome.requests, attempted))
        # Bound each provider independently so an early provider cannot displace later evidence.
        clipped = replace(outcome, hits=(), status="partial", truncated=True, error_code=outcome.error_code or "SEARCH_HIT_BUDGET_EXCEEDED")
        remaining = self.config.search.max_result_bytes - max(len(_OUTCOME.dump_json(replace(outcome, hits=()))), len(_OUTCOME.dump_json(clipped)))
        if remaining < 0:
            raise MediaWorkflowError("SEARCH_RESULT_BUDGET_EXCEEDED", "Source diagnostics exceed the checkpoint budget")
        keep = 0
        for hit in outcome.hits:
            remaining -= len(_HIT.dump_json(hit)) + bool(keep)
            if remaining < 0:
                break
            keep += 1
        if keep < len(outcome.hits):
            outcome = replace(clipped, hits=outcome.hits[:keep])
        public = {
            "processed": outcome.requests,
            "total": outcome.requests,
            "unit": "requests",
            "source_id": outcome.source_id,
            "source_rank": rank,
            "enable_rapid": enable_rapid,
            "outcome": source_outcome_view(outcome),
        }
        await self._save(key, public, asdict(outcome))
        return outcome


class JobPageProgress:
    """One bounded encrypted envelope per source, including independently advancing public channels."""

    def __init__(self, evidence, key, source_id, query, streams):
        self.evidence, self.key, self.source_id, self.query = evidence, key, source_id, query
        self.streams: dict[int, SearchStream] = streams
        # Existing streams store a positional cursor into the original keyword order.
        step = self.evidence.steps.get(self.key, {})
        self.uses_legacy_season_keywords = bool(streams) and step.get("season_keyword_plan_version") != _SEASON_KEYWORD_PLAN_VERSION
        self.lock = asyncio.Lock()

    def stream(self, index: int = 0) -> SearchStream | None:
        return self.streams.get(index)

    @property
    def has_pages(self) -> bool:
        return bool(self.streams)

    @property
    def full(self) -> bool:
        return bool(self.evidence.steps.get(self.key, {}).get("page_budget_exceeded"))

    async def attempt(self) -> None:
        # Charge the read before dispatch so an unknown outcome still counts after a worker exit.
        async with self.lock:
            prior = self.evidence.steps[self.key]
            if prior.get("page_budget_exceeded"):
                raise MediaWorkflowError("SEARCH_HIT_BUDGET_EXCEEDED", "Search page evidence reached its limit")
            step = {**prior, "requests_dispatched": prior.get("requests_dispatched", 0) + 1}
            await self.evidence.execution.store.checkpoint(self.evidence.execution.claim, self.key, step)
            self.evidence.steps[self.key] = step

    def partial(self, reason: str) -> SourceOutcome:
        hits = SourceHits(self.query, self.evidence.config.search.max_hits)
        requests = pages = 0
        channels = {}
        retry_at = entry = None
        for _, stream in sorted(self.streams.items()):
            outcome = stream.outcome
            for hit in outcome.hits:
                hits.add(hit)
            requests += outcome.requests
            pages += outcome.pages
            channels.update(outcome.channel_errors)
            if outcome.retry_at_ms is not None:
                retry_at = max(retry_at or 0, outcome.retry_at_ms)
            entry = entry or outcome.user_entry_url
        return SourceOutcome(self.source_id, "partial", hits.values(), requests, pages, True, reason, retry_at, channels, entry)

    async def save(self, position: SearchPosition, outcome: SourceOutcome, *, stream: int = 0, done: bool = False) -> None:
        async with self.lock:
            config = self.evidence.config.search
            step = self.evidence.steps[self.key]
            if step.get("page_budget_exceeded"):
                raise MediaWorkflowError("SEARCH_HIT_BUDGET_EXCEEDED", "Search page evidence reached its limit")
            snapshots = sorted({**self.streams, stream: SearchStream(position, outcome, done)}.items())
            streams = {index: replace(state, outcome=replace(state.outcome, hits=())) for index, state in snapshots}
            remaining = config.max_result_bytes - len(_STREAMS.dump_json(streams))
            if remaining < 0:
                raise MediaWorkflowError("SEARCH_RESULT_BUDGET_EXCEEDED", "Search page metadata exceeds the checkpoint budget")
            # Match the live merge order even if concurrent public channels complete out of order.
            selected = SourceHits(self.query, config.max_hits)
            for _, state in snapshots:
                for hit in state.outcome.hits:
                    selected.add(hit)
            allowed = {hit.hit_id for hit in selected.values()}
            clipped = False
            for index, state in snapshots:
                keep = []
                clipped_rejections = False
                for hit in state.outcome.hits:
                    if hit.hit_id not in allowed and DISCOVERY_REJECTION in hit.source_ref:
                        # Losing a diagnostic sample should leave other channels free to read their next pages.
                        clipped_rejections = True
                        continue
                    size = len(_HIT.dump_json(hit)) + bool(keep)
                    if hit.hit_id in allowed and size <= remaining:
                        keep.append(hit)
                        remaining -= size
                    else:
                        clipped = True
                outcome = replace(state.outcome, hits=tuple(keep))
                if clipped_rejections:
                    outcome = replace(outcome, status="partial" if outcome.status == "success" else outcome.status, truncated=True)
                streams[index] = replace(state, outcome=outcome)
            public = {
                "source_id": self.source_id,
                "deadline_ms": step["deadline_ms"],
                "processed": sum(state.outcome.pages for state in streams.values()),
                "unit": "pages",
                "page_budget_exceeded": clipped,
                "requests_dispatched": step.get("requests_dispatched", 0),
            }
            if not self.uses_legacy_season_keywords:
                public["season_keyword_plan_version"] = _SEASON_KEYWORD_PLAN_VERSION
            await self.evidence._save(self.key, public, _STREAMS.dump_python(streams, mode="json"), running=True)
            self.streams = streams
            if clipped:
                raise MediaWorkflowError("SEARCH_HIT_BUDGET_EXCEEDED", "Search page evidence reached its limit")
