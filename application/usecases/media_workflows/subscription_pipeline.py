"""Execute a frozen subscription by coordinating durable acquisition and STRM jobs."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any, Protocol

from application.usecases.media_workflows.subscription_finalize import SubscriptionFinalize
from application.usecases.media_workflows.subscription_steps import _POLL_MS, _episode_set, _episodes, _wanted_files, attempt_phase, saved_steps
from application.usecases.media_workflows.transfer_jobs import (
    TransferCoordinator,
    operation_digest,
    read_candidate,
    read_entry,
    read_evidence,
    record_inventory_file,
)
from domain.media_workflows.acquisition import CloudDownloadRequest, MagnetCandidate, SourceCandidate, TransferRequest
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import EpisodeKey
from domain.media_workflows.models import CommandContext, JobClaim, JobCommand
from domain.media_workflows.policies import evaluate_quality
from domain.media_workflows.search import ResourceHit, ResourceProvenance, SearchQuery, SearchResult, SourceOutcome
from domain.media_workflows.states import TERMINAL_JOB_STATES
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.config import MediaConfig, SubscriptionQuality
from services.media_workflows.jobs.registry import JobExecution, JobOutcome, JobRegistry
from services.media_workflows.library.parser import VIDEO_EXTENSIONS, extension, normalized_title
from services.media_workflows.library.planner import subscription_file_filter
from services.media_workflows.library.verification import relative_directory_names
from services.media_workflows.search.coordinator import merge_hit
from services.media_workflows.search.normalizer import offline_file_evidence
from services.media_workflows.search.policy import effective_providers, filter_reason
from services.media_workflows.search.results import freeze_result
from services.media_workflows.search.selector import CandidatePolicy
from services.media_workflows.season_mappings import release_mappings
from services.media_workflows.stores.analysis import AnalysisStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.subscriptions import SubscriptionStore, json_value
from services.media_workflows.subscriptions.artwork import artwork, artwork_year
from services.media_workflows.subscriptions.inventory import InventoryStore, plan_inventory

if TYPE_CHECKING:
    from application.usecases.media_workflows.offline_jobs import OfflineJobs
    from application.usecases.media_workflows.search import SearchUsecase
    from services.media_workflows.stores.outbox import OutboxStore

_MAX_ACTIVE = 12
_DAY_MS = 86_400_000
_RETRYABLE_TARGETS = {"RAPID_MISS", "TARGET_RAPID_MISS", "SHARE_ACCESS_REJECTED"}
_CAPACITY_ERRORS = {"TARGET_SPACE_LOW", "TARGET_SPACE_UNKNOWN"}
_REVIEW_JOB = {"waiting_review"}


class SubscriptionMetadata(Protocol):
    async def details(self, media_type: str, tmdb_id: int) -> dict: ...
    async def season(self, tmdb_id: int, season: int) -> dict: ...


type Unlock = Callable[[JobExecution, ResourceHit, MediaConfig, SearchQuery], Awaitable[ResourceHit]]
type ReconcileUnlock = Callable[[JobExecution, ResourceHit, MediaConfig, SearchQuery], Awaitable[ResourceHit | None]]
type Organize = Callable[[JobExecution, dict, dict[EpisodeKey, dict]], Awaitable[JobOutcome | None]]


def _read_hit(raw: dict) -> ResourceHit:
    return ResourceHit(
        **{
            **raw,
            "evidence": read_evidence(raw["evidence"]),
            "provenance": tuple(ResourceProvenance(**item) for item in raw["provenance"]),
        }
    )


def _read_search(raw: dict) -> SearchResult:
    outcomes = tuple(SourceOutcome(**{**outcome, "hits": tuple(_read_hit(hit) for hit in outcome["hits"])}) for outcome in raw["outcomes"])
    return SearchResult(tuple(_read_hit(item) for item in raw["hits"]), raw["status"], outcomes, raw["truncated"])


def _fits(found: SearchResult, max_bytes: int) -> bool:
    return len(json_value(asdict(found)).encode()) <= max_bytes


def _leading_hits(found: SearchResult, count: int) -> SearchResult:
    """The first ``count`` merged hits, each source keeping only its copies of them, marked as a truncated, partial search."""
    kept = found.hits[:count]
    ids = {hit.hit_id for hit in kept}
    outcomes = tuple(replace(outcome, hits=tuple(hit for hit in outcome.hits if hit.hit_id in ids)) for outcome in found.outcomes)
    return replace(found, hits=kept, outcomes=outcomes, truncated=True, status="partial" if found.status == "success" else found.status)


def _fit_discovery(found: SearchResult, max_bytes: int) -> SearchResult:
    """Keep the longest run of leading hits that fits the frozen result budget instead of failing the round.

    Only source outcomes too large to store even without hits still fail it.
    """
    if _fits(found, max_bytes):
        return found
    low, high = 0, len(found.hits)
    while low < high:
        middle = (low + high + 1) // 2
        if _fits(_leading_hits(found, middle), max_bytes):
            low = middle
        else:
            high = middle - 1
    trimmed = _leading_hits(found, low)
    if not _fits(trimmed, max_bytes):
        raise MediaWorkflowError("SEARCH_RESULT_BUDGET_EXCEEDED", "discovery evidence exceeds the frozen result budget")
    return trimmed


def _air(value: object) -> int | None:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.combine(date.fromisoformat(value), datetime.min.time(), tzinfo=UTC)
        return int(moment.timestamp() * 1000)
    except ValueError:
        return None


@dataclass
class _Run:
    """One run attempt as ``SubscriptionPipeline._execute`` builds it up, phase by phase."""

    execution: JobExecution
    args: dict
    steps: dict
    config: MediaConfig
    metadata: dict
    item: dict
    known: dict[EpisodeKey, int | None]
    wanted: Any = None
    inventory_item: dict = field(default_factory=dict)
    inventory: Any = None
    query: SearchQuery | None = None
    initial: dict = field(default_factory=dict)
    demand: Any = None
    search_view: dict | None = None
    result_flags: dict = field(default_factory=dict)
    files: dict[str, dict] = field(default_factory=dict)
    received: dict[EpisodeKey, dict] = field(default_factory=dict)

    def plan(self, verified):
        return plan_inventory(
            self.item["selection"],
            self.known,
            verified=frozenset(verified),
            now_ms=self.metadata["now_ms"],
            ended=self.metadata["ended"],
            total_known=self.metadata["total_known"],
        )


@dataclass
class _Acquisitions:
    """Candidates this run already tried, the failures counted so far, and the episodes those failures block."""

    attempted: set[int]
    failed: int
    failure_code: str | None
    blocked: frozenset[EpisodeKey]

    @classmethod
    def from_checkpoint(cls, state: dict) -> _Acquisitions:
        return cls(
            {int(value) for value in state.get("attempted", [])},
            state.get("failed", 0),
            state.get("failure_code") or state.get("capacity_error"),
            _episode_set(state.get("blocked", [])),
        )

    def checkpoint(self) -> dict:
        return {"attempted": sorted(self.attempted), "failed": self.failed, "blocked": _episodes(self.blocked), "failure_code": self.failure_code}

    def offline_unmatched(self) -> None:
        self.failed += 1
        self.failure_code = self.failure_code or "OFFLINE_OUTPUT_NO_MATCH"

    def transfer_failed(self, code: str | None, candidate: dict) -> None:
        self.failed += 1
        if not self.failure_code or code in _CAPACITY_ERRORS and self.failure_code not in _CAPACITY_ERRORS:
            self.failure_code = code or "TRANSFER_VERIFICATION_FAILED"
        if code not in _RETRYABLE_TARGETS:
            self.blocked |= _episode_set(candidate["source"]["evidence"]["episodes"])


def _next_candidates(candidates: list[dict], attempted: set[int], needed: set[EpisodeKey]) -> list[int]:
    """Untried candidates, in frozen order, that each still cover a needed episode; at most ``_MAX_ACTIVE``."""
    chosen = []
    for index, candidate in enumerate(candidates):
        relevant = _episode_set(candidate["source"]["evidence"]["episodes"]) & needed
        if index in attempted or not relevant:
            continue
        chosen.append(index)
        needed.difference_update(relevant)
        if len(chosen) >= _MAX_ACTIVE:
            break
    return chosen


@dataclass
class _OfflineOutput:
    """The files a finished offline download reported; its staging directory is looked up on first need."""

    value: dict
    binding: str
    root: str
    stored_paths: dict
    stage: Any = None


def _same_offline_file(observed, entry, binding) -> bool:
    return (
        (observed.binding_id, observed.file_id, observed.name, observed.is_dir) == (binding, entry.file_id, entry.name, False)
        and observed.size == entry.size
        and bool(observed.sha1)
        and observed.sha1 == entry.sha1
    )


def _policy_allows(evidence, observed, policy) -> bool:
    return not (
        not evaluate_quality(evidence, policy.quality).allowed
        or policy.extensions is not None
        and extension(observed.name) not in policy.extensions
        or policy.min_bytes is not None
        and observed.size < policy.min_bytes
        or policy.max_bytes is not None
        and observed.size > policy.max_bytes
    )


class SubscriptionPipeline(SubscriptionFinalize):
    def __init__(
        self,
        jobs: JobStore,
        store: SubscriptionStore,
        inventory: InventoryStore,
        metadata: SubscriptionMetadata,
        search: SearchUsecase,
        transfers: TransferCoordinator,
        offline: OfflineJobs | None,
        drive: MediaDrivePort,
        outbox: OutboxStore,
        *,
        space_guard: Callable[[dict], Awaitable[None]] | None = None,
        unlock: Unlock | None = None,
        reconcile_unlock: ReconcileUnlock | None = None,
        organize: Organize | None = None,
    ):
        self.jobs, self.store, self.inventory, self.metadata = jobs, store, inventory, metadata
        self.search, self.transfers, self.offline, self.drive, self.outbox = search, transfers, offline, drive, outbox
        self.space_guard, self.unlock, self.organize = space_guard, unlock, organize
        self.reconcile_unlock = reconcile_unlock
        self.db = store.db
        from application.usecases.media_workflows.subscription_library import SubscriptionLibrary

        self.library = SubscriptionLibrary(self.db, jobs, drive)

    def register(self, registry: JobRegistry) -> None:
        from services.media_workflows.library.analyzer import Analyzer
        from services.media_workflows.library.scanner import Scanner
        from services.media_workflows.stores.library import LibraryStore

        if "library.scan" not in registry.kinds:
            scanner = Scanner(LibraryStore(self.db, self.jobs), self.drive)
            registry.register("library.scan", scanner.handle, control=scanner.control)
        if "library.analyze" not in registry.kinds:
            registry.register("library.analyze", Analyzer(self.library.analyses, None).handle)
        registry.register("subscription.run", self.handle, control=self.control)

    async def run(self, claim: JobClaim) -> JobOutcome:
        job = await self.jobs.execution_details(claim)
        latest = job["attempts"][-1]
        return await self.handle(
            JobExecution(
                claim,
                job,
                self.jobs,
                CommandContext(**latest["trigger_context"]),
                latest["span_id"],
            )
        )

    async def handle(self, execution: JobExecution) -> JobOutcome:
        try:
            return await self._execute(execution)
        except MediaWorkflowError as exc:
            if exc.code == "INVENTORY_UNAVAILABLE":
                return JobOutcome("waiting_retry", available_at_ms=self.jobs.clock() + _POLL_MS, code=exc.code)
            raise

    async def _execute(self, execution: JobExecution) -> JobOutcome:
        args, steps = execution.job["input"], saved_steps(execution)
        if (final := steps.get("finalize")) and final["job_state"] in TERMINAL_JOB_STATES:
            return JobOutcome(final["job_state"], final["result"], code=final.get("code"))
        run = await self._start(execution, args, steps)
        if (outcome := await self._inspect_before_acquisition(run)) is not None:
            return outcome
        run.demand = run.plan(run.inventory.satisfying)
        acquired = await self._acquire_missing(run)
        if isinstance(acquired, JobOutcome):
            return acquired
        run.search_view, run.result_flags = acquired
        await self._verify_delivery(run)
        if (outcome := await self._organize_received(run)) is not None:
            return outcome
        await self._save(execution, "organize", {"skipped": not run.item["policy"]["organize"]})
        if (outcome := await self._strm_analysis(run)) is not None:
            return outcome
        strm = await self._strm(execution, run.item, run.files, steps.get("strm"))
        if isinstance(strm, JobOutcome):
            return strm
        return await self._finalize(execution, run.item, run.inventory, run.known, run.demand, run.search_view, strm, run.result_flags, run.received)

    async def _start(self, execution: JobExecution, args: dict, steps: dict) -> _Run:
        item = args["subscription"]
        config = MediaConfig.model_validate(execution.job["config_snapshot"])
        await self.drive.verify_binding(item["target"]["binding_id"])
        metadata = steps.get("metadata") or await self._metadata(item)
        item = {
            **item,
            "policy": {
                **item["policy"],
                "file_filter": subscription_file_filter(config.organization, item["media_type"], metadata["canonical"], item["policy"]["file_filter"]),
            },
        }
        known = {EpisodeKey(**row["episode"]): row["air_at_ms"] for row in metadata["episodes"]}
        return _Run(execution, args, steps, config, metadata, item, known)

    async def _inspect_before_acquisition(self, run: _Run) -> JobOutcome | None:
        """Read the target before acquiring: adopt library files already there, apply the upgrade baseline, record the starting inventory."""
        execution, item = run.execution, run.item
        run.wanted = run.plan(()).wanted
        run.inventory_item = {**item, "refetch_excluded_file_ids": []} if item.get("upgrade_baseline") else item
        run.inventory = await self.inventory.inspect(run.inventory_item, drive=self.drive, required=run.wanted)
        if "metadata" not in run.steps:
            await self._save(execution, "metadata", run.metadata)
            await self._record_artwork(execution, item["subscription_id"], run.metadata)
        run.query, _ = self._query(item, run.args, run.metadata, run.config)
        library = await self.library.prepare(execution, item, run.metadata, run.query, phase="inventory_library", files=run.inventory.satisfying)
        if isinstance(library, JobOutcome):
            return library
        run.inventory = await self.inventory.inspect(item, drive=self.drive, required=run.wanted)
        await self._apply_upgrade_baseline(run)
        initial = run.steps.get("inventory")
        if initial is None:
            initial = {"verified": _episodes(run.inventory.satisfying), "unknown": _episodes(run.inventory.unknown)}
            await self._save(execution, "inventory", initial)
        run.initial = initial
        return None

    async def _apply_upgrade_baseline(self, run: _Run) -> None:
        """When upgrades replace existing versions, freeze the files that already satisfy each episode as the run's baseline."""
        target = run.item["target"]
        cleanup = run.config.subscription_defaults.cleanup
        if run.args.get("refetch") or not (cleanup.upgrade_cloud_for(target["binding_id"]) or cleanup.upgrade_strm_for(target["binding_id"])):
            return
        upgrade = run.steps.get("upgrade_inventory")
        if upgrade is None:
            existing = await self.inventory.inspect({**run.item, "refetch_excluded_file_ids": []}, drive=self.drive, required=run.wanted)
            upgrade = {"baseline": {f"{episode.season}:{episode.episode}": file for episode, file in existing.satisfying.items()}}
            await self._save(run.execution, "upgrade_inventory", upgrade)
        run.item = {
            **run.item,
            "upgrade_baseline": upgrade["baseline"],
            "refetch_excluded_file_ids": sorted({file["file_id"] for file in upgrade["baseline"].values()}),
        }
        run.inventory = await self.inventory.inspect(run.item, drive=self.drive, required=run.wanted)

    async def _acquire_missing(self, run: _Run) -> tuple[dict | None, dict] | JobOutcome:
        if run.demand.missing:
            return await self._acquire(run.execution, run.item, run.metadata, run.demand, run.inventory, run.config, run.steps)
        for phase in ("search", "select", "acquire"):
            if phase not in run.steps:
                await self._save(run.execution, phase, {"skipped": True})
        return run.steps.get("select", {}).get("search"), {}

    async def _verify_delivery(self, run: _Run) -> None:
        """Re-read the target after acquisition, then record what it verified and what this attempt received."""
        if run.item.get("upgrade_baseline"):
            run.inventory_item = {**run.item, "refetch_excluded_file_ids": []}
        if run.demand.missing or run.item.get("upgrade_baseline"):
            run.inventory = await self.inventory.inspect(run.inventory_item, drive=self.drive, required=run.wanted)
        run.demand = run.plan(run.inventory.satisfying)
        run.files = _wanted_files(run.inventory.satisfying, run.demand.wanted)
        await self._save(
            run.execution,
            "verify",
            {"verified": _episodes(run.inventory.satisfying), "unknown": _episodes(run.inventory.unknown), "verified_files": len(run.files)},
        )
        run.received = await self._received_files(run.execution, run.inventory, run.initial)

    async def _organize_received(self, run: _Run) -> JobOutcome | None:
        """Organize newly received files from a confirmed analysis, then re-read the target."""
        execution, item, args = run.execution, run.item, run.args
        to_organize = run.received.keys() - _episode_set(run.initial["verified"])
        if not (item["policy"]["organize"] and run.steps.get("organize", {}).get("state") != "confirmed" and to_organize):
            return None
        if self.organize is None:
            return JobOutcome("waiting_review", result={"outcome": "organization_review_required"}, code="ANALYSIS_REVIEW_REQUIRED")
        if not args.get("analysis_ref"):
            reference = await self.library.prepare(execution, item, run.metadata, run.query, phase="delivery_library", files=run.inventory.satisfying)
            if isinstance(reference, JobOutcome):
                return reference
            args["automatic_analysis_ref"] = reference
        organized = await self.organize(execution, item, {key: run.received[key] for key in to_organize})
        if organized is not None:
            return organized
        run.inventory = await self.inventory.inspect(run.inventory_item, drive=self.drive, required=run.wanted)
        run.demand = run.plan(run.inventory.satisfying)
        run.files = _wanted_files(run.inventory.satisfying, run.demand.wanted)
        run.received = await self._received_files(execution, run.inventory, run.initial)
        return None

    async def _strm_analysis(self, run: _Run) -> JobOutcome | None:
        """Organized STRM output needs an analysis of the delivered files; prepare one when the run has none."""
        args = run.args
        profile = args.get("target_snapshot", {}).get("strm_profile") or {}
        if not (
            run.files
            and run.item["policy"]["generate_strm"]
            and profile.get("mode") == "organized"
            and not (args.get("analysis_ref") or profile.get("analysis_ref"))
        ):
            return None
        reference = args.get("automatic_analysis_ref")
        if reference is None:
            reference = await self.library.prepare(run.execution, run.item, run.metadata, run.query, phase="delivery_library", files=run.inventory.satisfying)
            if isinstance(reference, JobOutcome):
                return reference
        args["automatic_analysis_ref"] = reference
        return None

    async def _save(self, execution: JobExecution, phase: str, value: dict, *, state: str = "confirmed") -> None:
        key = attempt_phase(execution, phase) if phase not in {"metadata", "upgrade_inventory"} else phase
        await self.jobs.checkpoint(execution.claim, key, {"state": state, "attempt_no": execution.claim.attempt_no, **value})

    async def _record_artwork(self, execution: JobExecution, subscription_id: str, metadata: dict) -> None:
        art = metadata.get("artwork") or {}
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, execution.claim)
            await self.store.record_artwork_in(
                tx, subscription_id, poster_path=art.get("poster_path"), backdrop_path=art.get("backdrop_path"), year=artwork_year(metadata.get("year"))
            )

    async def _metadata(self, item: dict) -> dict:
        from services.media_workflows.library.matcher import canonical_media, catalog_season_years, catalog_titles

        kind, identity = item["media_type"], item["tmdb_id"]
        details = await self.metadata.details(kind, identity)
        canonical = canonical_media(kind, details)
        if canonical["tmdb_id"] != identity:
            raise MediaWorkflowError("MEDIA_IDENTITY_MISMATCH", "订阅媒体目录返回了其他条目")
        original = details.get("original_name") or details.get("original_title")
        year_source = details.get("first_air_date") or details.get("release_date")
        year = int(year_source[:4]) if isinstance(year_source, str) and year_source[:4].isdigit() else None
        now = self.jobs.clock()
        if kind == "movie":
            episodes = [{"episode": asdict(EpisodeKey(kind, identity, -1, -1)), "air_at_ms": _air(details.get("release_date"))}]
            return {
                "episodes": episodes,
                "ended": True,
                "total_known": True,
                "now_ms": now,
                "year": year,
                "original_title": original,
                "season_names": [],
                "aliases": catalog_titles(details),
                "canonical": canonical,
                "artwork": artwork(details),
            }
        selection = item["selection"]
        season_rows = details.get("seasons")
        catalog = {
            row["season_number"]: row
            for row in season_rows or ()
            if isinstance(row, dict) and type(row.get("season_number")) is int and row["season_number"] >= 0
        }
        chosen = selection["seasons"] if selection["mode"] == "explicit" else [key for key in sorted(catalog) if key or selection["include_specials"]]
        total_known = bool(chosen) and all(key in catalog for key in chosen)
        result, names = [], []
        season_years = catalog_season_years(details)
        for number in chosen:
            detail = await self.metadata.season(identity, number)
            season_years.update(catalog_season_years({"seasons": [{**detail, "season_number": number}]}))
            if isinstance(detail.get("name"), str):
                names.append(detail["name"])
            unique = {}
            for episode in detail.get("episodes", ()):
                if type(episode.get("episode_number")) is int and episode["episode_number"] > 0:
                    unique[episode["episode_number"]] = _air(episode.get("air_date"))
            if catalog.get(number, {}).get("episode_count") != len(unique):
                total_known = False
            result.extend({"episode": asdict(EpisodeKey(kind, identity, number, episode)), "air_at_ms": air_at} for episode, air_at in unique.items())
        ended = details.get("status") in {"Ended", "Canceled", "Cancelled"} and details.get("in_production") is not True
        return {
            "episodes": result,
            "ended": ended,
            "total_known": total_known,
            "now_ms": now,
            "year": year,
            "original_title": original,
            "season_names": names,
            "season_years": season_years,
            "aliases": catalog_titles(details),
            "canonical": {**canonical, "season_years": season_years},
            "artwork": artwork(details),
        }

    def _query(self, item: dict, args: dict, metadata: dict, config: MediaConfig) -> tuple[SearchQuery, CandidatePolicy]:
        policy, quality = item["policy"], item["policy"]["quality"]
        providers = policy.get("source_providers")
        target_provider = (args.get("target_snapshot") or {}).get("provider_id", "pan115")
        effective = effective_providers(
            policy["enable_rapid"], self.search.rapid_providers, tuple(providers) if providers is not None else None, target_provider
        )
        ordered = tuple(args["effective_sources"])
        query = SearchQuery(
            item["media_type"],
            item["tmdb_id"],
            item["title"],
            metadata["original_title"],
            metadata["year"],
            tuple(item["selection"]["seasons"]),
            tuple(metadata["season_names"]),
            tuple(policy["search_keywords"]),
            ordered,
            effective,
            ("share", "magnet") if target_provider == "pan115" else ("share",),
            policy["enable_rapid"],
            target_provider=target_provider,
            target_binding_id=item["target"]["binding_id"],
            aliases=tuple(metadata.get("aliases", ())),
            season_years=metadata.get("season_years", {}),
            episode_mappings=release_mappings(config.season_mappings, item["media_type"], item["tmdb_id"]),
        )
        filter_ = subscription_file_filter(config.organization, item["media_type"], metadata["canonical"], policy["file_filter"])
        extensions = filter_["extensions"]
        candidate_policy = CandidatePolicy(
            item["selection"],
            SubscriptionQuality.model_validate(quality).at_revision(item["revision"]),
            tuple(value.lstrip(".") for value in extensions) if extensions is not None else tuple(sorted(VIDEO_EXTENSIONS)),
            filter_["min_bytes"],
            filter_["max_bytes"],
            ordered,
        )
        return query, candidate_policy

    async def _search_plan(self, execution, item, metadata, demand, inventory, config, steps) -> dict:
        stored = steps.get("select")
        stored_discovery = steps.get("search")
        if stored and not stored.get("unlock_pending"):
            return stored
        previous = steps.get("previous_selection")
        if not stored and previous and demand.missing <= _episode_set(previous["missing"]):
            # Freeze the order for this attempt before acquire records candidate indices.
            selected = {**previous, "attempt_no": execution.claim.attempt_no}
            await self._save(execution, "select", selected)
            return selected
        recovered = bool(stored or stored_discovery and await self._unlock_receipt(execution))
        config = config.with_search_validation(item["policy"].get("validation_budget"))
        args = execution.job["input"]
        query, policy = self._query(item, args, metadata, config)
        if recovered:
            found = await self._reconcile_search_unlocks(execution, steps)
            if found is None:
                raise MediaWorkflowError("UNLOCK_OUTCOME_UNKNOWN", "解锁结果尚待来源核验")
        elif stored_discovery:
            found = _read_search(stored_discovery["discovery"])
        else:
            query, _, found = await self.search.discover_for_job(
                execution,
                query,
                config,
                source_override=tuple(args["effective_sources"]),
                manual_sources=tuple(item["manual_sources"]),
                candidate_policy=policy,
            )
            found = _fit_discovery(found, config.search.max_result_bytes)
            await self._save(execution, "search", {"discovery": asdict(found)})
        unlock_errors = {}
        if self.unlock and not recovered:
            found, unlock_errors = await self._unlock_matching(execution, found, query, policy, config, demand)
        deadline = self.jobs.clock() + config.search.budget_seconds * 1000
        decisions, selection_status = await self.search.select(
            query,
            found,
            config,
            policy,
            frozenset(inventory.satisfying),
            deadline,
            candidate_filter=lambda decision: self._deliverable_candidate(decision, item, metadata, demand, policy),
        )
        if unlock_errors:
            decisions = tuple(
                replace(decision, reason_code=unlock_errors[decision.candidate_id]) if decision.candidate_id in unlock_errors else decision
                for decision in decisions
            )
        public = freeze_result(
            found,
            decisions,
            effective_sources=list(query.requested_sources),
            policy_revision=item["revision"],
            enable_rapid=query.enable_rapid,
            selection_status=selection_status,
            expires_at_ms=self.jobs.clock() + config.retention.job_days * _DAY_MS,
            max_candidates=config.search.max_candidates,
            max_bytes=config.search.max_result_bytes,
        )
        candidates = []
        for decision in decisions:
            source = decision.source
            if decision.decision == "accepted" and isinstance(source, (SourceCandidate, MagnetCandidate)):
                candidates.append({"mode": decision.acquisition_mode, "source": asdict(source)})
        selected = {
            "search": public,
            "missing": _episodes(demand.missing),
            "candidates": candidates[: config.search.max_candidates],
            "unlock_pending": any(code in {"UNLOCK_OUTCOME_UNKNOWN", "OPERATION_OUTCOME_UNKNOWN"} for code in unlock_errors.values()),
        }
        await self._save(execution, "select.reconciled" if recovered else "select", selected)
        return selected

    @staticmethod
    def _deliverable_candidate(decision, item, metadata, demand, policy):
        if decision.decision != "accepted":
            return decision
        source = decision.source
        if isinstance(source, MagnetCandidate) and source.pack_season is not None:
            catalogued = tuple(EpisodeKey(**row["episode"]) for row in metadata["episodes"] if row["episode"]["season"] == source.pack_season)
            source = replace(source, evidence=replace(source.evidence, episodes=catalogued))
            decision = replace(decision, source=source)
        episodes = frozenset(source.evidence.episodes)
        if not episodes & demand.missing or not isinstance(source, MagnetCandidate) and not episodes <= demand.wanted:
            return replace(decision, decision="rejected", reason_code="EPISODE_NOT_CURRENTLY_REQUIRED")
        if baseline := item.get("upgrade_baseline"):
            from application.usecases.media_workflows.subscription_lifecycle import quality_rank

            file = {"name": source.evidence.title, "size": getattr(source, "expected_size", None), "quality": source.evidence.quality}
            rank = quality_rank(file, policy.quality, media_type=item["media_type"])
            if not any(
                (previous := baseline.get(f"{ep.season}:{ep.episode}")) is None or rank > quality_rank(previous, policy.quality, media_type=item["media_type"])
                for ep in episodes & demand.missing
            ):
                return replace(decision, decision="rejected", reason_code="QUALITY_NOT_BETTER")
        return decision

    async def _unlock_matching(self, execution, found, query, policy, config, demand):
        replacements, errors = {}, {}
        for hit in self._search_hits(found):
            if hit.access_state != "locked" or hit.resource_kind != "share" or filter_reason(hit, query):
                continue
            evidence = hit.evidence
            if not evidence.episodes or not set(evidence.episodes) <= demand.wanted or not set(evidence.episodes) & demand.missing:
                continue
            titles = {normalized_title(value) for value in (query.title, query.original_title, *query.aliases) if value}
            if (
                normalized_title(evidence.title) not in titles
                and "TMDB_EXPLICIT_ID" not in evidence.reasons
                or not query.accepts_year(evidence.year, tuple(episode.season for episode in evidence.episodes))
                or "TMDB_ID_CONFLICT" in evidence.reasons
                or hit.reported_tmdb_id is not None
                and hit.reported_tmdb_id != query.tmdb_id
                or hit.reported_media_type not in {None, query.media_type}
                or not evaluate_quality(evidence, policy.quality).allowed
            ):
                continue
            try:
                unlocked = await self.unlock(execution, hit, config, query)
            except MediaWorkflowError as exc:
                if exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                    raise
                errors[hit.hit_id] = exc.code
                if exc.code in {"UNLOCK_OUTCOME_UNKNOWN", "OPERATION_OUTCOME_UNKNOWN"}:
                    break
            else:
                if filter_reason(unlocked, query) is None:
                    replacements[hit.hit_id] = unlocked
        return self._replace_unlocked(found, replacements), errors

    @staticmethod
    def _search_hits(found):
        hits = {hit.hit_id: hit for hit in found.hits}
        for outcome in found.outcomes:
            for hit in outcome.hits:
                merge_hit(hits, hit)
        return hits.values()

    @staticmethod
    def _replace_unlocked(found, replacements):
        return (
            replace(
                found,
                hits=tuple(replacements.get(hit.hit_id, hit) for hit in found.hits),
                outcomes=tuple(replace(outcome, hits=tuple(replacements.get(hit.hit_id, hit) for hit in outcome.hits)) for outcome in found.outcomes),
            )
            if replacements
            else found
        )

    async def _unlock_receipt(self, execution):
        return await self.db.fetchone(
            """SELECT state FROM mw_operation_receipts WHERE job_id=? AND kind='resource.unlock' AND state IN ('dispatched','unknown','confirmed')
               ORDER BY state='confirmed',operation_key LIMIT 1""",
            (execution.claim.job_id,),
        )

    async def _reconcile_search_unlocks(self, execution, steps) -> SearchResult | None:
        stored = steps.get("search")
        if stored is None or self.reconcile_unlock is None:
            return None
        found = _read_search(stored["discovery"])
        config = MediaConfig.model_validate(execution.job["config_snapshot"])
        args = execution.job["input"]
        query, _ = self._query(args["subscription"], args, steps["metadata"], config)
        replacements = {}
        for hit in self._search_hits(found):
            if hit.access_state == "locked" and hit.provenance and hit.provenance[0].source_id in {"re0", "dian115"}:
                if ready := await self.reconcile_unlock(execution, hit, config, query):
                    replacements[hit.hit_id] = ready
        receipt = await self._unlock_receipt(execution)
        if receipt is None or receipt["state"] != "confirmed":
            return None
        return self._replace_unlocked(found, replacements)

    async def _acquire(self, execution, item, metadata, demand, inventory, config, steps):
        selected = await self._search_plan(execution, item, metadata, demand, inventory, config, steps)
        search, candidates = selected["search"], selected["candidates"]
        if selected.get("unlock_pending"):
            return JobOutcome("reconciling", {"search": search, "outcome": "unlock_unknown"}, code="UNLOCK_OUTCOME_UNKNOWN")
        state = steps.get("acquire", {})
        progress = _Acquisitions.from_checkpoint(state)
        assigned = state.get("assigned", [])
        children = state.get("children", {})
        query, _ = self._query(item, execution.job["input"], metadata, config)
        if assigned and not children:
            children = await self._submit_selected(execution, item, candidates, assigned, query=query)
            await self._save(execution, "acquire", {**state, "children": children}, state="waiting")
        if children:
            settled = await self._settle_children(execution, item, metadata, demand, steps, search, candidates, assigned, children, progress)
            if settled is not None:
                return settled
        refreshed = await self.inventory.inspect(item, drive=self.drive, required=demand.wanted) if children else inventory
        chosen = _next_candidates(candidates, progress.attempted, set(demand.wanted) - set(refreshed.satisfying) - set(progress.blocked))
        checkpoint = progress.checkpoint()
        if chosen:
            frozen = {**checkpoint, "assigned": chosen, "children": {}}
            await self._save(execution, "acquire", frozen, state="waiting")
            child_map = await self._submit_selected(execution, item, candidates, chosen, query=query)
            await self._save(execution, "acquire", {**frozen, "children": child_map}, state="waiting")
            return self._wait(execution, list(child_map.values()), search)
        await self._save(execution, "acquire", checkpoint)
        return search, {"transfer_failures": progress.failed, "attempted": len(progress.attempted), "failure_code": progress.failure_code}

    async def _settle_children(self, execution, item, metadata, demand, steps, search, candidates, assigned, children, progress) -> JobOutcome | None:
        """Count how each submitted acquisition ended; an outcome means the attempt waits or stops here."""
        statuses = await self._jobs(children.values())
        if any(row["state"] in _REVIEW_JOB for row in statuses.values()):
            return JobOutcome("waiting_review", {"search": search, "dependency_job_ids": list(children.values())}, code="OPERATION_OUTCOME_UNKNOWN")
        if any(row["state"] not in TERMINAL_JOB_STATES for row in statuses.values()):
            return self._wait(execution, list(children.values()), search)
        initially_missing = demand.wanted - _episode_set(steps["inventory"]["verified"])
        for index in assigned:
            candidate, row = candidates[index], statuses[children[str(index)]]
            if candidate["mode"] != "pan115_offline" and row["parent_job_id"] != execution.claim.job_id:
                continue
            if candidate["mode"] == "pan115_offline" and row["state"] == "succeeded":
                if (outcome := await self._count_offline(execution, item, metadata, demand, candidate, row, initially_missing, progress)) is not None:
                    return outcome
            elif row["state"] != "succeeded":
                progress.transfer_failed(row["error_code"], candidate)
            progress.attempted.add(index)
        return None

    async def _count_offline(self, execution, item, metadata, demand, candidate, row, initially_missing, progress) -> JobOutcome | None:
        try:
            matched = await self._register_offline(execution, item, metadata, demand, candidate, row["result"], initially_missing)
        except MediaWorkflowError as exc:
            if exc.code in {"BINDING_BUSY", "CLOUD_PATH_BUSY"}:
                return JobOutcome("waiting_retry", available_at_ms=self.jobs.clock() + _POLL_MS, code=exc.code)
            if exc.code == "OPERATION_OUTCOME_UNKNOWN":
                return JobOutcome("reconciling", available_at_ms=self.jobs.clock() + _POLL_MS, code=exc.code)
            raise
        if not matched:
            progress.offline_unmatched()
        return None

    async def _submit_selected(self, execution, item, candidates, chosen, *, query=None) -> dict[str, str]:
        if self.space_guard:
            await self.space_guard(item)
        target, owner = item["target"], item["owner_key"]
        result = {}
        for index in chosen:
            candidate = candidates[index]
            raw = candidate["source"]
            key = self._transfer_key(execution, item, candidate)
            if candidate["mode"] == "pan115_offline":
                if self.offline is None:
                    raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "offline acquisition is unavailable")
                magnet = MagnetCandidate(
                    raw["candidate_id"],
                    raw["infohash"],
                    raw["magnet_secret_ref"],
                    read_evidence(raw["evidence"]),
                    tuple(ResourceProvenance(**item) for item in raw["provenance"]),
                    expected_file=raw.get("expected_file"),
                )
                result[str(index)] = await self.offline.submit_or_attach(
                    execution.claim,
                    CloudDownloadRequest(key, magnet, target["binding_id"], target["root_id"], owner, query=query),
                )
            else:
                ids = await self.transfers.submit(
                    execution.claim,
                    (
                        TransferRequest(
                            key,
                            read_candidate(raw),
                            target["binding_id"],
                            target["root_id"],
                            owner,
                        ),
                    ),
                    effective_file_filter=item["policy"]["file_filter"],
                )
                result[str(index)] = ids[0]
        return result

    @staticmethod
    def _transfer_key(execution, item, candidate) -> str:
        identity = {"job": execution.claim.job_id, "candidate": candidate["source"]["candidate_id"], "target": item["target"]}
        if execution.claim.attempt_no > 1:
            identity["attempt"] = execution.claim.attempt_no
        return "subtransfer_" + operation_digest(identity)

    async def _register_offline(self, execution, item, metadata, demand, candidate, value, initially_missing) -> bool:
        if not value.get("output_complete"):
            return False
        args = execution.job["input"]
        query, policy = self._query(item, args, metadata, MediaConfig.model_validate(execution.job["config_snapshot"]))
        root, binding = item["target"]["root_id"], item["target"]["binding_id"]
        if not await self.transfers._reserve_binding(execution.claim, binding):
            raise MediaWorkflowError("BINDING_BUSY", "subscription target account is busy")
        inventory = await self.inventory.inspect(item, drive=self.drive, required=demand.wanted)
        missing = set(demand.wanted) - inventory.satisfying.keys()
        requested = initially_missing & _episode_set(candidate["source"]["evidence"]["episodes"])
        if requested and requested.isdisjoint(missing):
            return True
        output = _OfflineOutput(value, binding, root, value.get("parent_names_by_file", {}))
        matched = False
        for raw in value.get("targets", []):
            if not missing:
                break
            found = await self._offline_file(output, read_entry(raw), query, policy, candidate, demand)
            if found is None:
                continue
            observed, evidence = found
            if missing.isdisjoint(evidence.episodes):
                # The inventory write can commit before the parent records its acquire checkpoint.
                matched |= bool(requested.intersection(evidence.episodes))
                continue
            await self._record_offline_file(execution, item, candidate, output, observed, evidence)
            missing.difference_update(evidence.episodes)
            matched = True
        return matched

    async def _offline_file(self, output, entry, query, policy, candidate, demand):
        """``(observed, evidence)`` for a downloaded file that is still the reported file and fits this run; None to skip it."""
        try:
            observed = await self.drive.stat(output.binding, entry.file_id)
        except MediaWorkflowError as exc:
            if exc.code == "NOT_FOUND":
                return None
            raise
        if not _same_offline_file(observed, entry, output.binding) or observed.parent_id not in {entry.parent_id, output.root}:
            return None
        parent_names = await self._offline_parent_names(output, entry, observed)
        if parent_names is None:
            return None
        evidence = offline_file_evidence(observed, parent_names, query, candidate["source"].get("expected_file"))
        if evidence is None or not evidence.episodes or not demand.wanted.issuperset(evidence.episodes) or not _policy_allows(evidence, observed, policy):
            return None
        return observed, evidence

    async def _offline_parent_names(self, output, entry, observed):
        """Directory names from the download's staging directory to the file; None when unreadable and the file is outside the root."""
        parent_names = tuple(output.stored_paths.get(entry.file_id, ()))
        if observed.parent_id == output.root and entry.file_id in output.stored_paths:
            return parent_names
        try:
            if output.stage is None:
                output.stage = await self.transfers.staging.confirmed_directory(f"{output.value['operation_key']}:stage", output.binding, output.root)
            path = await relative_directory_names(self.drive, output.binding, entry.parent_id, output.stage.file_id)
        except MediaWorkflowError as exc:
            if exc.code != "NOT_FOUND":
                raise
            path = None
        if path is None and observed.parent_id != output.root:
            return None
        return parent_names if path is None else path

    async def _record_offline_file(self, execution, item, candidate, output, observed, evidence) -> None:
        """Move a file found outside the target root into it, then record its episodes in the inventory."""
        if observed.parent_id != output.root:
            reference = SourceCandidate(candidate["source"]["candidate_id"], "pan115", {}, None, evidence, observed.size, observed.sha1, ())
            operation = "offline_target_" + operation_digest({"job": execution.claim.job_id, "file": observed.file_id, "root": output.root})
            observed = await self.transfers._promote(
                execution.claim,
                TransferRequest(operation, reference, output.binding, output.root, item["owner_key"]),
                observed,
            )
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
            await record_inventory_file(tx, observed, evidence.episodes, self.jobs.clock())

    async def _strm(self, execution, item, files, previous) -> dict | JobOutcome:
        if not item["policy"]["generate_strm"]:
            await self._save(execution, "strm", {"skipped": True})
            return {"required": 0, "committed": 0, "changed": 0, "files": {}}
        profile_id = item["strm_profile_id"]
        if not files:
            await self._save(execution, "strm", {"skipped": True})
            return {"required": 0, "committed": 0, "changed": 0, "files": {}}
        existing = await self.db.fetchall(
            """SELECT artifact_id,file_id FROM mw_artifacts WHERE profile_id=? AND state='committed'
               AND file_id IN (SELECT value FROM json_each(?))""",
            (profile_id, json_value(list(files))),
        )
        managed = {row["file_id"]: row["artifact_id"] for row in existing}
        args = execution.job["input"]
        profile = args["target_snapshot"].get("strm_profile") or {}
        reference = (
            (args.get("analysis_ref") or profile.get("analysis_ref") or args.get("automatic_analysis_ref")) if profile.get("mode") == "organized" else None
        )
        child = previous.get("child_job_id") if previous and previous.get("analysis_ref") == reference else None
        missing = [source for source in files.values() if source["file_id"] not in managed]
        if missing and not child:
            try:
                child = await self._strm_child(execution, item, missing, reference, len(managed))
            except MediaWorkflowError as exc:
                if exc.code != "ANALYSIS_REVIEW_REQUIRED":
                    raise
                return JobOutcome("waiting_review", result={"outcome": "strm_analysis_review_required"}, code=exc.code)
        error_code = None
        if child:
            state = (await self._jobs([child]))[child]
            if state["state"] not in TERMINAL_JOB_STATES:
                if state["state"] in _REVIEW_JOB:
                    return JobOutcome("waiting_review", code=state["error_code"] or "STRM_MAPPING_PENDING")
                return self._wait(execution, [child], None)
            error_code = state["error_code"]
        # Multiple inventory reviews can commit different files through distinct STRM children.
        changed_row = await self.db.fetchone(
            """SELECT count(DISTINCT json_extract(r.receipt_json,'$.artifact_id'))
               FROM mw_operation_receipts r JOIN mw_jobs j USING(job_id)
               WHERE j.kind='strm.generate' AND j.parent_job_id=? AND j.dedupe_key GLOB ?
                 AND r.state='confirmed' AND r.kind IN ('write_strm','relocate_strm') AND json_extract(r.receipt_json,'$.changed')=1""",
            (execution.claim.job_id, f"subscription-strm:{execution.claim.job_id}:{execution.claim.attempt_no}:*"),
        )
        changed = changed_row[0]
        await self._save(execution, "strm", {"child_job_id": child, "analysis_ref": reference, "committed": len(managed), "changed": changed})
        return {"required": len(files), "committed": len(managed), "changed": changed, "files": managed, "error_code": error_code}

    async def _strm_child(self, execution, item, missing, reference, committed: int) -> str:
        args = execution.job["input"]
        snapshot = args["target_snapshot"]
        profile, mappings = snapshot.get("strm_profile"), snapshot.get("mappings")
        if profile is None:
            raise MediaWorkflowError("STRM_MAPPING_PENDING", "subscription run lacks a frozen STRM profile")
        refs = [{key: source[key] for key in ("binding_id", "file_id", "size", "sha1")} for source in missing]
        if profile["mode"] == "organized":
            await self._confirmed_strm_targets(item, missing, reference)
            if args.get("refetch") or item.get("upgrade_baseline"):
                profile = {**profile, "refetch_suffix": ".refetch-" + execution.claim.job_id}
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
            child = await self.jobs.create_in(
                tx,
                JobCommand(
                    "strm.generate",
                    profile["profile_id"],
                    f"subscription-strm:{job['job_id']}:{execution.claim.attempt_no}:"
                    + operation_digest({"analysis_ref": reference, "file_refs": sorted(refs, key=lambda source: source["file_id"])}),
                    {
                        "profile_id": profile["profile_id"],
                        "profile": profile,
                        "mappings": mappings,
                        "file_refs": refs,
                        "analysis_ref": reference,
                        "mode": "incremental",
                        "task_timeout_seconds": profile["task_timeout_seconds"],
                    },
                    job["config_revision"],
                    item["owner_key"],
                    execution.context,
                    parent_job_id=job["job_id"],
                ),
            )
            await self.jobs.checkpoint_in(
                tx,
                execution.claim,
                attempt_phase(execution, "strm"),
                {"state": "waiting", "child_job_id": child.job_id, "analysis_ref": reference, "committed": committed},
            )
        return child.job_id

    async def _confirmed_strm_targets(self, item: dict, files: list[dict], reference: dict | None) -> None:
        review = MediaWorkflowError("ANALYSIS_REVIEW_REQUIRED", "organized STRM requires a confirmed analysis covering acquired targets")
        if reference is None:
            raise review
        store = AnalysisStore(self.db, self.jobs)
        file_ids = {file["file_id"] for file in files}
        try:
            matches = await store.confirmed_matches(
                reference["analysis_id"],
                reference["revision"],
                binding_id=item["target"]["binding_id"],
                file_ids=tuple(file_ids),
            )
        except MediaWorkflowError as exc:
            if exc.code in {"NOT_FOUND", "ANALYSIS_REVIEW_REQUIRED"}:
                raise review from None
            raise
        actual = {file["file_id"]: file for file in files}
        covered = set()
        for match in matches:
            if (match["media_type"], match["tmdb_id"]) != (item["media_type"], item["tmdb_id"]):
                continue
            output = match.get("organization_target") or match["metadata"]
            file_id = output["file_id"]
            observed = actual.get(file_id)
            if observed and all(observed.get(field) == output.get(field) for field in ("binding_id", "parent_id", "name", "size", "sha1")):
                covered.add(file_id)
        if file_ids != covered:
            raise review

    async def _jobs(self, ids) -> dict:
        rows = await self.db.fetchall(
            """SELECT job_id,parent_job_id,state,result_json,error_code,dedupe_key FROM mw_jobs WHERE job_id IN (SELECT value FROM json_each(?))""",
            (json_value(list(ids)),),
        )
        return {
            row["job_id"]: {
                "state": row["state"],
                "parent_job_id": row["parent_job_id"],
                "error_code": row["error_code"],
                "dedupe_key": row["dedupe_key"],
                "result": json.loads(row["result_json"] or "null"),
            }
            for row in rows
        }

    def _wait(self, execution, ids, search) -> JobOutcome:
        return JobOutcome(
            execution.job["state"] if execution.job["state"] in {"waiting_external", "reconciling"} else "waiting_external",
            {"dependency_job_ids": ids, **({"search": search} if search else {})},
            available_at_ms=self.jobs.clock() + _POLL_MS,
        )

    async def control(self, execution: JobExecution) -> JobOutcome:
        job = await self.db.fetchone("SELECT cancel_requested_at_ms,error_code FROM mw_jobs WHERE job_id=?", (execution.claim.job_id,))
        steps = saved_steps(execution)
        if (outcome := await self._settle_unlocks(execution, steps)) is not None:
            return outcome
        if await self.jobs.has_unresolved(execution.claim):
            try:
                await self.transfers.reconcile_promotions(execution.claim)
            except MediaWorkflowError as exc:
                if exc.code != "OPERATION_OUTCOME_UNKNOWN":
                    raise
                return JobOutcome(execution.job["state"], available_at_ms=self.jobs.clock() + _POLL_MS, code=exc.code)
        if job["cancel_requested_at_ms"] is not None:
            await self.library.cancel_pending(execution)
            return JobOutcome("cancelled")
        if job["error_code"] == "TASK_TIMEOUT":
            return JobOutcome("failed", code="TASK_TIMEOUT")
        if (outcome := await self._dependency_outcome(execution, steps)) is not None:
            return outcome
        if execution.job["state"] == "reconciling" and await self.jobs.has_unresolved(execution.claim):
            return JobOutcome("waiting_review", code="OPERATION_OUTCOME_UNKNOWN")
        return JobOutcome("queued", available_at_ms=self.jobs.clock())

    async def _settle_unlocks(self, execution: JobExecution, steps: dict) -> JobOutcome | None:
        """Reconcile resource unlocks whose outcome is still unknown before the run goes on."""
        selected = steps.get("select")
        unlock = await self._unlock_receipt(execution)
        pending_unlock = unlock is not None and (unlock["state"] != "confirmed" or selected is None)
        if not (pending_unlock or selected and selected.get("unlock_pending")):
            return None
        try:
            recovered = await self._reconcile_search_unlocks(execution, steps)
        except MediaWorkflowError as exc:
            if exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                raise
            if exc.code == "UNLOCK_OUTCOME_UNKNOWN":
                return JobOutcome(execution.job["state"], available_at_ms=self.jobs.clock() + _POLL_MS, code=exc.code)
            return JobOutcome("waiting_review", code=exc.code)
        if not recovered:
            return JobOutcome("waiting_review", code="UNLOCK_OUTCOME_UNKNOWN")
        return None

    async def _dependency_outcome(self, execution: JobExecution, steps: dict) -> JobOutcome | None:
        """Wait for the child jobs the run started, or surface the first one waiting for review."""
        acquire, strm = steps.get("acquire", {}), steps.get("strm", {})
        dependency_ids = list(acquire.get("children", {}).values())
        dependency_ids.extend(self.library.dependencies(execution))
        if strm.get("child_job_id"):
            dependency_ids.append(strm["child_job_id"])
        organize_id = steps.get("organize", {}).get("child_job_id")
        if organize_id:
            dependency_ids.append(organize_id)
        if not dependency_ids:
            return None
        statuses = await self._jobs(dependency_ids)
        review = next((value for value in statuses.values() if value["state"] == "waiting_review"), None)
        if review:
            return JobOutcome("waiting_review", code=review["error_code"] or "OPERATION_OUTCOME_UNKNOWN")
        if any(value["state"] not in TERMINAL_JOB_STATES for value in statuses.values()):
            return self._wait(execution, dependency_ids, steps.get("select", {}).get("search"))
        return None
