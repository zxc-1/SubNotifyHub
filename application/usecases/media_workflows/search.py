"""Frozen, side-effect-bounded searches and versioned credential commands."""

import asyncio
import json
import logging
from dataclasses import asdict, dataclass, replace
from functools import partial
from hashlib import sha256

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.jobs import JobCommand
from domain.media_workflows.library import EpisodeKey
from domain.media_workflows.policies import QualityPolicy, evaluate_quality
from domain.media_workflows.search import SearchQuery, SearchResult
from domain.media_workflows.states import TERMINAL_JOB_STATES
from ports.media_workflows.search import BuiltinSearchSourcesPort
from services.media_workflows.config import MediaConfig, SubscriptionQuality
from services.media_workflows.jobs.registry import JobExecution, JobOutcome, JobRegistry
from services.media_workflows.library.matcher import canonical_media, catalog_season_years, catalog_titles
from services.media_workflows.library.planner import subscription_file_filter
from services.media_workflows.search.checkpoints import SearchCheckpoints
from services.media_workflows.search.coordinator import SearchCoordinator, merge_hit
from services.media_workflows.search.normalizer import ResourceNormalizer
from services.media_workflows.search.policy import SOURCE_IDS, effective_providers, filter_reason, plan_sources
from services.media_workflows.search.results import freeze_result, page_candidates, partial_search_reason
from services.media_workflows.search.selector import CandidateDecision, CandidatePolicy, rank_decisions, select_candidates, select_magnets
from services.media_workflows.search.site_links import PUBLIC_SEARCH_PAGES, public_search_url
from services.media_workflows.search.telegram_private import TelegramPrivateSource
from services.media_workflows.season_mappings import release_mappings
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.subscriptions import SubscriptionStore
from services.media_workflows.subscriptions.inventory import InventoryStore

_CREDENTIAL_FIELDS = {"re0": frozenset({"app_secret"}), "dian115": frozenset({"api_key"}), "tg_private": frozenset({"api_hash", "proxy_auth"})}
_DAY_MS = 86_400_000
_SHARE_EMPTY = "SHARE_EMPTY"
_LOG = logging.getLogger(__name__)


def _quality(policy: dict, revision: int) -> QualityPolicy:
    return SubscriptionQuality.model_validate(policy.get("quality") or {}).at_revision(revision)


def _configured(fields: dict) -> bool:
    return bool(fields.get("api_hash") or fields.get("proxy_auth") or fields.get("api_key") or fields.get("app_secret"))


def _validate_credential(source_id: str, secret: dict) -> None:
    if source_id not in _CREDENTIAL_FIELDS or not secret or not secret.keys() <= _CREDENTIAL_FIELDS[source_id]:
        raise MediaWorkflowError("VALIDATION_ERROR", "Invalid search credential fields")
    for key, value in secret.items():
        if key == "proxy_auth":
            if value is None:
                continue
            if (
                not isinstance(value, dict)
                or value.keys() != {"username", "password"}
                or not all(isinstance(part, str) and 1 <= len(part) <= 512 for part in value.values())
            ):
                raise MediaWorkflowError("VALIDATION_ERROR", "Invalid Telegram proxy credential")
        elif not isinstance(value, str) or not 1 <= len(value.strip()) <= 1024:
            raise MediaWorkflowError("VALIDATION_ERROR", "Invalid search credential")


def _planned_hits(result, query) -> list:
    """Every hit once, manual sources first, paired with the reason it fails the query (None when it passes)."""
    hits = {}
    for outcome in result.outcomes:
        for hit in outcome.hits:
            merge_hit(hits, hit)
    for hit in result.hits:
        merge_hit(hits, hit)
    ordered_hits = sorted(hits.values(), key=lambda hit: not any(origin.source_id == "manual" for origin in hit.provenance))
    return [(hit, filter_reason(hit, query)) for hit in ordered_hits]


@dataclass
class _ValidationCounts:
    """Share verifications attempted in one selection, and discovered shares that proved valid."""

    attempted: int = 0
    valid_discovered: int = 0


class SearchUsecase:
    def __init__(
        self,
        config,
        jobs,
        requests,
        secrets,
        *,
        builtin_sources: BuiltinSearchSourcesPort,
        telegram=None,
        extra_source_factory=None,
        expand_share=None,
        crawler_pool=None,
        rapid_providers=(),
        extra_source_status=None,
        extra_source_status_in=None,
        re0_account=None,
        catalog=None,
    ):
        self.config, self.jobs, self.requests, self.secrets = config, jobs, requests, secrets
        self.builtin_sources = builtin_sources
        self.telegram, self.extra_source_factory, self.expand_share = telegram, extra_source_factory, expand_share
        self.crawler_pool, self.rapid_providers = crawler_pool, rapid_providers
        self.extra_source_status = extra_source_status
        self.extra_source_status_in = extra_source_status_in
        self.re0_account = re0_account
        self.catalog = catalog

    def register(self, registry: JobRegistry) -> None:
        registry.register("subscription.search", self.job_handler)

    async def _available(self, config, *, tx=None, telegram_status=None) -> dict[str, str | None]:
        credential_sources = dict.fromkeys(PUBLIC_SEARCH_PAGES, "SEARCH_NOT_CONFIGURED")
        site_status = self.extra_source_status_in if tx is not None else self.extra_source_status
        for source_id in PUBLIC_SEARCH_PAGES:
            if site_status is not None or config.site_access_mode(source_id) != "api":
                continue
            section = getattr(config, source_id)
            reference = section.credential_ref
            reason = "SEARCH_AUTH_REQUIRED"
            if reference:
                try:
                    await self.secrets.get(reference, purpose="search_credential", owner_ref=f"search:{source_id}", now_ms=wall_time_ms(), tx=tx)
                except MediaWorkflowError as exc:
                    reason = exc.code
                else:
                    reason = None
            credential_sources[source_id] = reason
        if self.telegram is not None and telegram_status is None and tx is None:
            telegram_status = await self.telegram.status()
        crawler_ready = self.crawler_pool is not None and await self.crawler_pool() is not None
        return {
            "tg_public": None
            if config.tg.base_url and any(ch.enabled and ch.access == "public" for ch in config.tg.channels)
            else "TELEGRAM_CHANNELS_NOT_CONFIGURED",
            "tg_private": (
                (telegram_status["reason"] or "SEARCH_AUTH_REQUIRED")
                if telegram_status and telegram_status["state"] != "ready"
                else "SEARCH_AUTH_REQUIRED"
                if not telegram_status
                else None
                if any(ch.enabled and ch.access == "private" for ch in config.tg.channels)
                else "TELEGRAM_CHANNELS_NOT_CONFIGURED"
            ),
            "pansou": None if config.pansou.base_url else "SEARCH_NOT_CONFIGURED",
            "re0": credential_sources["re0"]
            or ("SEARCH_AUTH_REQUIRED" if not (config.re0.client_id and config.re0.redirect_uri) else "SEARCH_PROTOCOL_UNVERIFIED"),
            "dian115": credential_sources["dian115"] or "SEARCH_SDK_REQUIRED",
            "crawler": None if crawler_ready else "CRAWLER_POOL_UNAVAILABLE",
            "manual": None,
        }

    async def source_snapshot_in(self, tx, config: MediaConfig) -> dict:
        """Freeze provider readiness and connected identities using the caller's transaction."""
        search = config.search
        uses_telegram = any(source.enabled and search.uses_telegram_account(source.id) for source in search.sources)
        telegram = await self.telegram.status_in(tx, search.tg_private) if self.telegram and uses_telegram else None
        readiness = await self._available(search, tx=tx, telegram_status=telegram)
        sites = await self.extra_source_status_in(tx, search) if self.extra_source_status_in else {}
        readiness.update(sites.get("readiness", {}))
        return {
            "readiness": readiness,
            "telegram_generation": telegram["account_generation"] if telegram else None,
            "re0_generation": sites.get("re0_generation"),
        }

    async def _unlock_readiness(self, config, available: dict[str, str | None]) -> set[str]:
        eligible = [
            source.id
            for source in config.sources
            if source.id in PUBLIC_SEARCH_PAGES
            and config.site_access_mode(source.id) == "api"
            and source.enabled
            and available[source.id] is None
            and (budget := getattr(config, source.id).unlock).enabled
            and budget.max_unlocks_per_run > 0
        ]
        if not eligible or self.extra_source_factory is None:
            return set()
        snapshot = {"re0_generation": await self.re0_account.generation()} if "re0" in eligible and self.re0_account else {}
        adapters = await self.extra_source_factory(config, ResourceNormalizer(self.secrets, owner_ref=LIBRARY_OWNER), **snapshot)
        ready = set()
        for source in eligible:
            probe = getattr(adapters.get(source), "unlock_ready", None)
            if probe is not None and await probe():
                ready.add(source)
        return ready

    async def sources(self, *, check_unlock: bool = False) -> dict:
        current = MediaConfig.model_validate((await self.config.get())["values"]).search
        available = await self._available(current)
        if self.extra_source_status:
            available.update(await self.extra_source_status(current))
        unlocks = await self._unlock_readiness(current, available) if check_unlock else set()
        configured = {source.id: (position, source.enabled) for position, source in enumerate(current.sources, 1)}
        items = []
        for source_id in (*configured, *(source for source in SOURCE_IDS if source not in configured)):
            order, enabled = configured.get(source_id, (None, False))
            reason = available[source_id]
            mode = current.site_access_mode(source_id) if source_id in PUBLIC_SEARCH_PAGES else None
            credentials_required = source_id in _CREDENTIAL_FIELDS and mode != "web"
            entry = None
            actions = ["manage_credentials"] if credentials_required else []
            if mode == "web":
                entry = public_search_url(source_id, "")
                actions = ["open_website"]
            elif mode == "telegram_bot":
                actions = ["manage_telegram_session"]
                if username := current.site_bot_username(source_id):
                    entry = f"https://t.me/{username}"
                    actions.append("open_bot")
            items.append(
                {
                    "id": source_id,
                    "in_plan": order is not None,
                    "enabled": enabled,
                    "order": order,
                    "available": reason is None,
                    "reason": reason,
                    "resource_kinds": ["magnet"] if source_id == "crawler" else ["share", "magnet"],
                    "access_mode": mode,
                    "user_entry_url": entry,
                    "supports_keywords": mode != "api" and source_id != "manual",
                    "supports_tmdb_id": mode == "api",
                    "supports_pagination": source_id in {"crawler", "tg_public", "tg_private"} or (source_id == "dian115" and mode in {"api", "web"}),
                    "credentials_required": credentials_required,
                    "unlock_ready": source_id in unlocks,
                    "actions": actions,
                }
            )
        return {"items": items, "next_cursor": None, "total": len(items)}

    async def credential(self, context, key: str, source_id: str, expected_revision: int, secret: dict) -> tuple[int, dict]:
        _validate_credential(source_id, secret)

        async def command(tx):
            current = await self._credential_section(tx, source_id, expected_revision)
            payload = {}
            if current.get("credential_ref"):
                payload = await self.secrets.get(
                    current["credential_ref"],
                    purpose="search_credential",
                    owner_ref=f"search:{source_id}",
                    now_ms=wall_time_ms(),
                    tx=tx,
                )
            payload.update(secret)
            if not _configured(payload):
                raise MediaWorkflowError("VALIDATION_ERROR", "No usable search credential was supplied")
            reference = await self.secrets.put(payload, purpose="search_credential", owner_ref=f"search:{source_id}", created_at_ms=wall_time_ms(), tx=tx)
            view = await self.config.update_in(
                tx,
                expected_revision,
                {"search": {source_id: {"credential_ref": reference}}},
                context.actor_key,
                credential_command=True,
            )
            return 200, {"revision": view["revision"], "configured": True}

        return await self.requests.execute(
            context.actor_key,
            f"search.credentials.{source_id}",
            key,
            {"expected_revision": expected_revision, "secret": secret},
            command,
        )

    async def revoke(self, context, key: str, source_id: str, expected_revision: int, secret_ref: str) -> tuple[int, dict]:
        if source_id not in _CREDENTIAL_FIELDS:
            raise MediaWorkflowError("VALIDATION_ERROR", "Source does not support encrypted credentials")

        async def command(tx):
            current = await self._credential_section(tx, source_id, expected_revision)
            revoked = await self.secrets.revoke(
                secret_ref,
                purpose="search_credential",
                owner_ref=f"search:{source_id}",
                now_ms=wall_time_ms(),
                tx=tx,
            )
            if not revoked:
                raise MediaWorkflowError("NOT_FOUND", "Search credential was not found")
            clear = current.get("credential_ref") == secret_ref
            patch = {"search": {source_id: {"credential_ref": None}}} if clear else {}
            view = await self.config.update_in(tx, expected_revision, patch, context.actor_key, credential_command=True)
            return 200, {"revision": view["revision"], "configured": bool(current.get("credential_ref")) and not clear}

        return await self.requests.execute(
            context.actor_key,
            f"search.credentials.revoke.{source_id}",
            key,
            {"expected_revision": expected_revision, "secret_ref": secret_ref},
            command,
        )

    async def _credential_section(self, tx, source_id: str, expected_revision: int) -> dict:
        row = await tx.fetchone(
            """SELECT c.revision,c.payload_json FROM mw_runtime_control r JOIN mw_config_versions c
               ON c.revision=r.active_config_revision WHERE r.singleton=1""",
        )
        if row["revision"] != expected_revision:
            raise MediaWorkflowError("REVISION_CONFLICT", "Search configuration changed", details={"current_revision": row["revision"]})
        return json.loads(row["payload_json"]).get("search", {}).get(source_id, {})

    async def preview(self, context, key: str, subscription_id: str, expected_revision: int, *, owner_key: str = LIBRARY_OWNER) -> tuple[int, dict]:
        async def command(tx):
            row = await tx.fetchone(
                """SELECT s.*,b.provider_id FROM mw_subscriptions s JOIN mw_bindings b USING(binding_id)
                                       WHERE subscription_id=? AND owner_key=?""",
                (subscription_id, owner_key),
            )
            if row is None or row["lifecycle"] == "archived":
                raise MediaWorkflowError("NOT_FOUND", "Subscription was not found")
            if row["revision"] != expected_revision:
                raise MediaWorkflowError("REVISION_CONFLICT", "Subscription changed", details={"current_revision": row["revision"]})
            from application.usecases.media_workflows.subscriptions import _allow_manual_source, _effective_policy

            control = await tx.fetchone(
                """SELECT c.revision,c.payload_json FROM mw_runtime_control r
                   JOIN mw_config_versions c ON c.revision=r.active_config_revision WHERE r.singleton=1"""
            )
            config = MediaConfig.model_validate_json(control["payload_json"])
            policy = _effective_policy(json.loads(row["policy_json"]), config)
            manual_sources = json.loads(row["manual_sources_json"])
            if any(source.get("enabled", True) and _allow_manual_source(source, policy, row["provider_id"]) for source in manual_sources):
                selected_sources = policy.get("search_sources")
                ordered = selected_sources if selected_sources is not None else [source.id for source in config.search.sources]
                policy["search_sources"] = ["manual", *(source for source in ordered if source != "manual")]
            selection = json.loads(row["selection_json"])
            inventory = await InventoryStore(tx).inspect(
                {
                    "media_type": row["media_type"],
                    "tmdb_id": row["tmdb_id"],
                    "target": {"binding_id": row["binding_id"], "root_id": row["target_root_id"]},
                    "selection": selection,
                    "policy": policy,
                    "revision": expected_revision,
                }
            )
            search = config.search
            selected = {source.source_id for source in plan_sources(search, policy.get("search_sources")) if not source.excluded_reason}
            uses_telegram = any(search.uses_telegram_account(site) for site in selected)
            telegram = await self.telegram.status_in(tx, search.tg_private) if uses_telegram and self.telegram else None
            re0 = (
                await self.re0_account.status_in(tx, search.re0) if self.re0_account and "re0" in selected and search.site_access_mode("re0") == "api" else None
            )
            payload = {
                "target_snapshot": {"binding_id": row["binding_id"], "provider_id": row["provider_id"]},
                "media_type": row["media_type"],
                "tmdb_id": row["tmdb_id"],
                "title": row["title"],
                "selection": selection,
                "policy": policy,
                "policy_revision": expected_revision,
                "telegram_generation": telegram["account_generation"] if telegram else None,
                "re0_generation": re0["account_generation"] if re0 else None,
                "manual_sources": manual_sources,
                "inventory": [{"season": episode.season, "episode": episode.episode} for episode in inventory.satisfying],
                "inventory_files": [
                    {"season": episode.season, "episode": episode.episode, "size": file["size"]} for episode, file in inventory.satisfying.items()
                ],
            }
            dedupe = sha256(f"{context.actor_key}\0{owner_key}\0{subscription_id}\0{key}".encode()).hexdigest()
            receipt = await self.jobs.create_in(
                tx,
                JobCommand(
                    "subscription.search",
                    subscription_id,
                    dedupe,
                    payload,
                    control["revision"],
                    owner_key,
                    context,
                ),
            )
            return 202, asdict(receipt)

        return await self.requests.execute(
            context.actor_key,
            "subscription.search",
            key,
            {"subscription_id": subscription_id, "expected_revision": expected_revision},
            command,
        )

    async def enrich_query(self, query: SearchQuery, *, include_specials: bool = False) -> SearchQuery:
        if self.catalog is None:
            return query
        try:
            async with asyncio.timeout(5):
                metadata = await self.catalog.details(query.media_type, query.tmdb_id)
        except (MediaWorkflowError, TimeoutError) as exc:
            if getattr(exc, "code", None) == "NOT_FOUND":
                raise
            _LOG.info("Search media enrichment unavailable", extra={"code": getattr(exc, "code", "UPSTREAM_TIMEOUT")})
            return query
        movie = query.media_type == "movie"
        original = metadata.get("original_title" if movie else "original_name")
        if not isinstance(original, str):
            original = None
        release = metadata.get("release_date" if movie else "first_air_date")
        year = int(release[:4]) if isinstance(release, str) and len(release) >= 5 and release[:4].isascii() and release[:4].isdecimal() else None
        names = []
        if not movie and isinstance(seasons := metadata.get("seasons"), list):
            for season in seasons:
                if not isinstance(season, dict) or not isinstance(name := season.get("name"), str):
                    continue
                if query.seasons and season.get("season_number") not in query.seasons:
                    continue
                if not query.seasons and season.get("season_number") == 0 and not include_specials:
                    continue
                names.append(name)
        return replace(
            query,
            original_title=original or query.original_title,
            year=year or query.year,
            season_names=tuple(dict.fromkeys((*query.season_names, *names))),
            aliases=tuple(dict.fromkeys((*query.aliases, *catalog_titles(metadata)))),
            season_years=catalog_season_years(metadata) if not movie else {},
            canonical=canonical_media(query.media_type, {"id": query.tmdb_id, **metadata}),
        )

    async def run_discovery(
        self,
        query: SearchQuery,
        config: MediaConfig,
        *,
        owner_ref: str,
        source_override=None,
        provider_override=None,
        telegram_generation=None,
        manual_sources=(),
        on_source=None,
        before_source=None,
        restored=None,
        page_progress=None,
        deadline_ms=None,
        resource_owner_ref=LIBRARY_OWNER,
        re0_generation=None,
        candidate_policy: CandidatePolicy | None = None,
    ) -> SearchResult:
        search = config.search
        normalizer = ResourceNormalizer(self.secrets, owner_ref=resource_owner_ref, candidate_policy=candidate_policy, cloud_patterns=search.tg.cloud_patterns)
        adapters = self.builtin_sources.discovery(search, normalizer, manual_sources=manual_sources, manual_owner_ref=owner_ref, crawler_pool=self.crawler_pool)
        if self.telegram is not None and telegram_generation is not None:
            adapters["tg_private"] = TelegramPrivateSource(self.telegram, search, generation=telegram_generation, normalizer=normalizer.telegram)
        if self.extra_source_factory:
            snapshot = {"re0_generation": re0_generation} if re0_generation is not None else {}
            if any(search.site_access_mode(site) == "telegram_bot" for site in PUBLIC_SEARCH_PAGES):
                snapshot["telegram_generation"] = telegram_generation
            adapters.update(await self.extra_source_factory(search, normalizer, **snapshot))
        return await SearchCoordinator(search, adapters, rapid_providers=self.rapid_providers, on_source=on_source, before_source=before_source).search(
            query,
            source_override=source_override,
            provider_override=provider_override,
            restored=restored,
            page_progress=page_progress,
            deadline_ms=deadline_ms,
        )

    async def discover_for_job(
        self, execution, query, config, *, source_override, manual_sources, enrich=None, candidate_policy: CandidatePolicy | None = None, evidence=None
    ):
        evidence = evidence or SearchCheckpoints(execution, self.config.db, self.secrets, config)
        query, deadline = await evidence.query(query, enrich, wall_time_ms)
        raw = execution.job["input"]
        restored, page_progress = {}, {}
        for rank, source in enumerate(plan_sources(config.search, source_override), 1):
            if outcome := await evidence.restore(rank, source.source_id):
                restored[rank] = await self._check_restored_identity(outcome, config.search, raw)
            else:
                progress = await evidence.pages(rank, source.source_id, query, candidate_policy)
                if progress.has_pages:
                    checked = await self._check_restored_identity(progress.partial("SEARCH_HIT_BUDGET_EXCEEDED"), config.search, raw)
                    if checked.status == "failed" or progress.full:
                        restored[rank] = await evidence.finish(rank, checked, query.enable_rapid)
                        continue
                page_progress[rank] = progress

        async def confirm_source(rank, outcome):
            if outcome.hits:
                outcome = await self._check_restored_identity(outcome, config.search, raw)
            return await evidence.finish(rank, outcome, query.enable_rapid)

        found = await self.run_discovery(
            query,
            config,
            owner_ref=execution.job["subject_ref"],
            resource_owner_ref=execution.job["owner_key"],
            source_override=source_override,
            provider_override=query.source_providers,
            telegram_generation=raw.get("telegram_generation"),
            re0_generation=raw.get("re0_generation"),
            manual_sources=manual_sources,
            on_source=confirm_source,
            before_source=evidence.begin,
            restored=restored,
            page_progress=page_progress,
            deadline_ms=deadline,
            candidate_policy=candidate_policy,
        )
        return query, deadline, found

    async def job_handler(self, execution: JobExecution) -> JobOutcome:
        config = MediaConfig.model_validate(execution.job["config_snapshot"])
        raw = execution.job["input"]
        if raw.get("mode") == "source_recheck":
            return await self._source_recheck(execution, config, raw)
        policy = raw["policy"]
        config = config.with_search_validation(policy.get("validation_budget"))
        source_override = tuple(value) if (value := policy.get("search_sources")) is not None else None
        provider_override = tuple(value) if (value := policy.get("source_providers")) is not None else None
        enable_rapid = policy.get("enable_rapid", False)
        target = raw.get("target_snapshot", {})
        target_provider = target.get("provider_id", "pan115")
        providers = effective_providers(enable_rapid, self.rapid_providers, provider_override, target_provider)
        query = SearchQuery(
            raw["media_type"],
            raw["tmdb_id"],
            raw["title"],
            policy.get("original_title"),
            policy.get("year"),
            tuple(raw["selection"].get("seasons", ())),
            tuple(policy.get("season_names") or ()),
            tuple(policy.get("search_keywords") or ()),
            (),
            providers,
            ("share", "magnet") if target_provider == "pan115" else ("share",),
            enable_rapid,
            target_provider=target_provider,
            target_binding_id=target.get("binding_id"),
            episode_mappings=release_mappings(config.season_mappings, raw["media_type"], raw["tmdb_id"]),
        )
        plan = plan_sources(config.search, source_override)
        order = tuple(source.source_id for source in plan if not source.excluded_reason)
        evidence = SearchCheckpoints(execution, self.config.db, self.secrets, config)
        query, _ = await evidence.query(query, partial(self.enrich_query, include_specials=raw["selection"].get("include_specials", False)), wall_time_ms)
        filter_ = subscription_file_filter(
            config.organization,
            query.media_type,
            query.canonical or {"title": query.title, "year": query.year, "original_title": query.original_title},
            policy.get("file_filter") or {},
        )
        selected = CandidatePolicy(
            raw["selection"],
            _quality(policy, raw["policy_revision"]),
            tuple(ext.lstrip(".").casefold() for ext in filter_["extensions"]) if filter_.get("extensions") is not None else None,
            filter_.get("min_bytes"),
            filter_.get("max_bytes"),
            order,
        )
        query, deadline, result = await self.discover_for_job(
            execution,
            query,
            config,
            source_override=source_override,
            manual_sources=raw["manual_sources"],
            candidate_policy=selected,
            evidence=evidence,
        )
        inventory = frozenset(
            EpisodeKey(query.media_type, query.tmdb_id, item["season"], item["episode"])
            for item in raw.get("inventory_files", raw["inventory"])
            if "size" not in item
            or ((selected.min_bytes is None or item["size"] >= selected.min_bytes) and (selected.max_bytes is None or item["size"] <= selected.max_bytes))
        )
        candidates, selection_status = await self.select(query, result, config, selected, inventory, deadline)
        frozen = freeze_result(
            result,
            candidates,
            effective_sources=list(order),
            policy_revision=raw["policy_revision"],
            enable_rapid=enable_rapid,
            selection_status=selection_status,
            expires_at_ms=wall_time_ms() + config.retention.job_days * _DAY_MS,
            max_candidates=config.search.max_candidates,
            max_bytes=config.search.max_result_bytes,
        )
        if result.status in {"failed", "not_configured", "unsupported"}:
            code = next((source.error_code for source in result.outcomes if source.status != "skipped" and source.error_code), "SEARCH_NOT_CONFIGURED")
            return JobOutcome("failed", result=frozen, code=code)
        if frozen["truncated"] or result.status == "partial" or selection_status != "complete":
            code, message = partial_search_reason(result, frozen, candidates)
            return JobOutcome("partial_success", result=frozen, code=code, message=message)
        return JobOutcome("succeeded", result=frozen)

    async def _check_restored_identity(self, outcome, config, raw):
        if outcome.status not in {"success", "partial"}:
            return outcome
        source = outcome.source_id
        credential_source = None
        reason = None
        if config.uses_telegram_account(source):
            credential_source = "tg_private"
            if self.telegram is None or await self.telegram.generation() != raw.get("telegram_generation"):
                reason = "SESSION_IDENTITY_CHANGED"
        elif source in PUBLIC_SEARCH_PAGES and config.site_access_mode(source) == "api":
            credential_source = source
            if source == "re0" and self.re0_account is not None and await self.re0_account.generation() != raw.get("re0_generation"):
                reason = "SESSION_IDENTITY_CHANGED"
        elif source == "tg_public" and config.tg_private.proxy.enabled:
            credential_source = "tg_private"
        if reason is None and credential_source and (ref := getattr(config, credential_source).credential_ref):
            try:
                await self.secrets.get(ref, purpose="search_credential", owner_ref=f"search:{credential_source}", now_ms=wall_time_ms())
            except MediaWorkflowError as exc:
                reason = exc.code
        return replace(outcome, status="failed", hits=(), truncated=False, error_code=reason, retry_at_ms=None) if reason else outcome

    async def _source_recheck(self, execution: JobExecution, config: MediaConfig, raw: dict) -> JobOutcome:
        item = raw["subscription"]
        owner = execution.job["owner_key"]
        sub_id = raw["subscription_id"]
        source = next((row for row in item["manual_sources"] if row["source_id"] == raw["source_id"]), None)
        if source is None:
            return JobOutcome("failed", code="NOT_FOUND")
        selection, policy = item["selection"], item["policy"]
        override = policy.get("source_providers")
        enabled = policy.get("enable_rapid", False)
        target = raw.get("target_snapshot", {})
        target_provider = target.get("provider_id", "pan115")
        providers = effective_providers(enabled, self.rapid_providers, tuple(override) if override is not None else None, target_provider)
        query = SearchQuery(
            item["media_type"],
            item["tmdb_id"],
            item["title"],
            policy.get("original_title"),
            policy.get("year"),
            tuple(selection.get("seasons", ())),
            (),
            (),
            (),
            providers,
            ("share", "magnet") if target_provider == "pan115" else ("share",),
            enabled,
            target_provider=target_provider,
            target_binding_id=target.get("binding_id"),
            episode_mappings=release_mappings(config.season_mappings, item["media_type"], item["tmdb_id"]),
        )
        normalizer = ResourceNormalizer(self.secrets, owner_ref=owner)
        local = self.builtin_sources.manual((source,), normalizer, 1, owner_ref=sub_id)
        deadline = wall_time_ms() + min(5, config.search.budget_seconds) * 1000
        result = await local.discover(query, (), deadline)
        state, reason = "valid", None
        if not result.hits:
            reason = result.error_code or "SEARCH_BUDGET_EXCEEDED"
            state = "invalid" if reason in {"CREDENTIAL_UNAVAILABLE", "MAGNET_BTIH_REQUIRED", "RESOURCE_LINK_UNSUPPORTED"} else "transient"
        else:
            hit = result.hits[0]
            if reason := filter_reason(hit, query):
                state = "invalid"
            elif hit.resource_kind == "share":
                if self.expand_share is None:
                    state, reason = "transient", "SHARE_VERIFICATION_UNAVAILABLE"
                else:
                    try:
                        expanded = await self.expand_share(hit, deadline, config.search.max_candidates, query=query)
                    except MediaWorkflowError as exc:
                        state, reason = "transient", exc.code
                    else:
                        if not expanded.complete:
                            state, reason = "transient", expanded.error_code or "SHARE_VERIFICATION_INCOMPLETE"
                        elif not expanded.candidates:
                            reason = _SHARE_EMPTY
        checked = wall_time_ms()
        next_check = checked + (_DAY_MS if state == "valid" else 300_000)
        updated = await SubscriptionStore(self.requests.db).record_source_validation(
            sub_id,
            owner,
            raw["source_id"],
            raw["source_revision"],
            state=state,
            checked_at_ms=checked,
            next_check_at_ms=next_check,
            reason=reason,
        )
        if not updated:
            return JobOutcome("failed", code="SOURCE_REVISION_CHANGED")
        outcome = "succeeded" if state == "valid" else "failed" if state == "invalid" else "partial_success"
        return JobOutcome(outcome, {"source_id": raw["source_id"], "validation_state": state, "reason": reason}, code=None if state == "valid" else reason)

    async def select(self, query, result, config, candidate_policy, inventory, deadline_ms, *, candidate_filter=None):
        # The aggregate hit limit does not decide which resources pass media selection.
        planned = _planned_hits(result, query)
        magnets = tuple(hit for hit, reason in planned if reason is None and hit.resource_kind == "magnet")
        decisions = list(select_magnets(query, magnets, inventory, candidate_policy))
        if candidate_filter is not None:
            decisions = [candidate_filter(row) for row in decisions]
        counts = _ValidationCounts()
        incomplete = False
        for hit, reason in planned:
            if reason is None and hit.resource_kind == "magnet":
                continue
            decision, reason, shares = await self._judge_hit(hit, reason, query, config, candidate_policy, inventory, deadline_ms, counts, candidate_filter)
            if shares is not None:
                decisions.extend(shares)
                continue
            incomplete |= decision == "review"
            quality = evaluate_quality(hit.evidence, candidate_policy.quality)
            decisions.append(CandidateDecision(hit.hit_id, hit.resource_kind, None, decision, reason, quality, hit))
        incomplete |= any(row.decision in {"review", "unavailable"} for row in decisions)
        return rank_decisions(decisions, candidate_policy), "partial" if incomplete else "complete"

    async def _judge_hit(self, hit, reason, query, config, candidate_policy, inventory, deadline_ms, counts, candidate_filter):
        """Decision and reason for a hit that is not a ready magnet; a verified share returns its file decisions instead."""
        if reason:
            return "rejected", reason, None
        if hit.access_state != "ready":
            return "review", "RESOURCE_ACCESS_REQUIRED" if hit.access_state == "locked" else "RESOURCE_LINK_UNSUPPORTED", None
        if hit.resource_kind != "share":
            return "review", "RESOURCE_KIND_UNKNOWN", None
        return await self._verify_share(hit, query, config, candidate_policy, inventory, deadline_ms, counts, candidate_filter)

    async def _verify_share(self, hit, query, config, candidate_policy, inventory, deadline_ms, counts, candidate_filter):
        budget = config.search.validation
        counts_as_discovered = not any(origin.source_id == "manual" for origin in hit.provenance)
        if self.expand_share is None:
            return "review", "SHARE_VERIFICATION_UNAVAILABLE", None
        if (
            counts.attempted >= budget.max_attempted
            or (counts_as_discovered and counts.valid_discovered >= budget.max_valid_discovered)
            or deadline_ms <= wall_time_ms()
        ):
            return "review", "SEARCH_VALIDATION_BUDGET_EXCEEDED", None
        counts.attempted += 1
        try:
            if counts.attempted > 1 and budget.interval_seconds:
                await asyncio.sleep(min(budget.interval_seconds, max(0, deadline_ms - wall_time_ms()) / 1000))
            async with asyncio.timeout(max(0, deadline_ms - wall_time_ms()) / 1000):
                expanded = await self.expand_share(hit, deadline_ms, config.search.max_candidates, query=query)
        except TimeoutError:
            return "review", "SHARE_VERIFICATION_TIMEOUT", None
        except MediaWorkflowError as exc:
            return "review", exc.code, None
        if not expanded.complete:
            return "review", expanded.error_code or "SHARE_VERIFICATION_INCOMPLETE", None
        if not expanded.candidates:
            return "rejected", _SHARE_EMPTY, None
        shares = select_candidates(query, expanded.candidates, inventory, candidate_policy)
        if candidate_filter is not None:
            shares = tuple(candidate_filter(row) for row in shares)
        if counts_as_discovered and any(item.decision == "accepted" for item in shares):
            counts.valid_discovered += 1
        return None, None, shares

    async def _result(self, job_id, owner_key):
        job = await self.jobs.get(job_id, owner_key=owner_key)
        if job["kind"] not in {"subscription.search", "subscription.run"}:
            raise MediaWorkflowError("NOT_FOUND", "Search result was not found")
        result = job.get("result") or {}
        if nested := result.get("search"):
            result = nested
        if (expires_at := result.get("expires_at_ms")) is not None and expires_at <= wall_time_ms():
            raise MediaWorkflowError("NOT_FOUND", "Search result has expired")
        return job, result

    async def get_result(self, job_id, *, owner_key: str = LIBRARY_OWNER):
        job, result = await self._result(job_id, owner_key)
        return {
            "complete": job["state"] in TERMINAL_JOB_STATES,
            "job_state": job["state"],
            "search_status": result.get("search_status"),
            "selection_status": result.get("selection_status", "pending"),
            "effective_sources": result.get("effective_sources", []),
            "policy_revision": result.get("policy_revision"),
            "enable_rapid": result.get("enable_rapid", False),
            "source_outcomes": result.get("source_outcomes", []),
            "counts": result.get("counts", {}),
            "truncated": result.get("truncated", False),
            "expires_at": result.get("expires_at"),
        }

    async def list_candidates(
        self,
        job_id,
        *,
        owner_key: str = LIBRARY_OWNER,
        limit: int = 50,
        cursor=None,
        decision=None,
        resource_kind=None,
    ):
        job, result = await self._result(job_id, owner_key)
        if job["state"] not in TERMINAL_JOB_STATES:
            raise MediaWorkflowError("SEARCH_RESULT_NOT_READY", "Search candidates are not frozen")
        return page_candidates(job, result.get("candidates", []), limit=limit, cursor=cursor, decision=decision, resource_kind=resource_kind)
