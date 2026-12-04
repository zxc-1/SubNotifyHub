"""Actor-bound HDHive quotes and one authorized unlock on the native queue."""

import json
from collections.abc import Callable
from dataclasses import asdict

from application.usecases.media_workflows import LIBRARY_OWNER
from application.usecases.subscription_entrypoints import entry_context
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import EpisodeKey, JobCommand, MediaActor, MediaEvidence, ResourceHit, ResourceProvenance
from services.media_workflows.config import MediaConfig, UnlockBudget
from services.media_workflows.db import SqlTransaction
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.search.normalizer import ResourceNormalizer
from services.media_workflows.search.re0_account import Re0AccountService
from services.media_workflows.search.resource_access import ResourceAccessService
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.secrets import SecretsStore

_KIND = "resource.unlock"
_RESULT_STEP = "manual_resource_result"
_SECRET_PURPOSE = "share_access"
_UNKNOWN = "UNLOCK_OUTCOME_UNKNOWN"
# Reads an HDHive or re0 page address into its link identity, or None when the host or path is not one of theirs.
HDHiveLinkParser = Callable[[str], object | None]
# Builds the HDHive source that quotes, checks and unlocks resources for one frozen search configuration.
HDHiveSourceFactory = Callable[..., object]


def _actor_scope(actor: MediaActor, chat_id: int) -> str:
    if LIBRARY_OWNER not in actor.scopes or not actor.key.startswith("tg:") or type(chat_id) is not int or not chat_id:
        raise MediaWorkflowError("NOT_FOUND", "当前用户没有媒体资源授权")
    return f"{actor.key}:chat:{chat_id}:hdhive"


def _hit_from_json(value: dict) -> ResourceHit:
    evidence = value["evidence"]
    return ResourceHit(
        **{
            **value,
            "evidence": MediaEvidence(
                evidence["title"],
                evidence["year"],
                tuple(EpisodeKey(**item) for item in evidence["episodes"]),
                evidence["quality"],
                evidence["confidence"],
                tuple(evidence["reasons"]),
            ),
            "provenance": tuple(ResourceProvenance(**item) for item in value["provenance"]),
        }
    )


class ManualResourceCommands:
    def __init__(
        self,
        jobs: JobStore,
        requests: IdempotencyStore,
        secrets: SecretsStore,
        resource_access: ResourceAccessService,
        re0_account: Re0AccountService,
        config: ConfigStore,
        *,
        parse_link: HDHiveLinkParser,
        source_factory: HDHiveSourceFactory,
        rapid_providers=(),
        quote_ttl_ms: int = 5 * 60_000,
    ) -> None:
        self.parse_link, self.source_factory = parse_link, source_factory
        self.jobs, self.requests, self.secrets = jobs, requests, secrets
        self.resource_access, self.re0_account, self.config = resource_access, re0_account, config
        self.rapid_providers = frozenset(rapid_providers)
        self.quote_ttl_ms = quote_ttl_ms
        self.db = requests.db

    def _source(self, config: MediaConfig, generation: int):
        return self.source_factory(
            config.search,
            self.re0_account,
            ResourceNormalizer(self.secrets, owner_ref=LIBRARY_OWNER, clock=self.jobs.clock),
            generation=generation,
        )

    def _policy(self, config: MediaConfig) -> tuple[bool, frozenset[str]]:
        enabled = config.subscription_defaults.enable_rapid
        providers = frozenset({"pan115"}) | self.rapid_providers if enabled else frozenset({"pan115"})
        assigned = config.subscription_defaults.source_providers
        return enabled, providers if assigned is None else providers.intersection(assigned)

    async def preview(self, actor: MediaActor, *, chat_id: int, url: str, media_identity: dict | None = None) -> dict:
        scope = _actor_scope(actor, chat_id)
        link = self.parse_link(url)
        if link is None:
            raise MediaWorkflowError("HDHIVE_URL_UNSUPPORTED", "HDHive 链接主机或路径不合法")
        current = await self.config.get()
        config = MediaConfig.model_validate(current["values"])
        generation = await self.re0_account.generation()
        source = self._source(config, generation)
        hits = await source.inspect_manual(link, media_identity=media_identity)
        _, providers = self._policy(config)
        now = self.jobs.clock()
        items = []
        for hit in hits:
            if hit.resource_kind not in {"share", "magnet"} or hit.resource_kind == "share" and hit.provider_id not in providers:
                continue
            cost = hit.source_ref.get("estimated_unlock_cost") if hit.access_state == "locked" else 0
            if type(cost) is not int or cost < 0:
                continue
            deadline = now + self.quote_ttl_ms
            quote_ref = await self.secrets.put(
                {"hit": asdict(hit), "cost": cost, "generation": generation, "config_revision": current["revision"], "expires_at_ms": deadline},
                purpose=_SECRET_PURPOSE,
                owner_ref=scope,
                created_at_ms=now,
                expires_at_ms=deadline,
            )
            items.append(
                {
                    "quote_ref": quote_ref,
                    "title": hit.evidence.title,
                    "cost": cost,
                    "provider_id": hit.provider_id,
                    "access_state": hit.access_state,
                    "expires_at_ms": deadline,
                }
            )
        if not items:
            raise MediaWorkflowError("HDHIVE_RESOURCE_UNAVAILABLE", "HDHive 资源缺少可核验的网盘、类型或价格")
        return {"items": items}

    async def confirm(self, actor: MediaActor, *, chat_id: int, quote_ref: str) -> dict:
        scope = _actor_scope(actor, chat_id)

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            try:
                proof = await self.secrets.get(
                    quote_ref,
                    purpose=_SECRET_PURPOSE,
                    owner_ref=scope,
                    now_ms=self.jobs.clock(),
                    tx=tx,
                )
            except MediaWorkflowError as exc:
                if exc.code == "CREDENTIAL_UNAVAILABLE":
                    raise MediaWorkflowError("HDHIVE_QUOTE_UNAVAILABLE", "报价不属于当前会话或已过期") from exc
                raise
            control = await tx.fetchone("SELECT runtime_instance_id,active_config_revision FROM mw_runtime_control WHERE singleton=1")
            if control["active_config_revision"] != proof["config_revision"]:
                raise MediaWorkflowError("HDHIVE_QUOTE_UNAVAILABLE", "授权配置变更，请重新读取价格")
            proof_ref = await self.secrets.put(
                proof,
                purpose=_SECRET_PURPOSE,
                owner_ref=scope,
                created_at_ms=self.jobs.clock(),
                tx=tx,
            )
            payload = {
                "proof_ref": proof_ref,
                "scope": scope,
                "chat_id": chat_id,
                "generation": proof["generation"],
                "expires_at_ms": proof["expires_at_ms"],
                "cost": proof["cost"],
            }
            context = entry_context(actor, "tg", f"native:{control['runtime_instance_id']}")
            receipt = await self.jobs.create_in(
                tx,
                JobCommand(_KIND, proof["hit"]["hit_id"], f"{_KIND}:{quote_ref}", payload, proof["config_revision"], LIBRARY_OWNER, context),
            )
            return 202, asdict(receipt)

        _, result = await self.requests.execute(actor.key, "hdhive.confirm", quote_ref, {"quote_ref": quote_ref, "chat_id": chat_id}, command)
        return result

    async def _resolve(self, execution: JobExecution, *, reconcile: bool) -> ResourceHit:
        args = execution.job["input"]
        now = self.jobs.clock()
        # The sealed quote survives its approval deadline solely for read-only recovery.
        proof = await self.secrets.get(
            args["proof_ref"],
            purpose=_SECRET_PURPOSE,
            owner_ref=args["scope"],
            now_ms=now,
        )
        hit = _hit_from_json(proof["hit"])
        config = MediaConfig.model_validate(execution.job["config_snapshot"])
        adapter = self._source(config, args["generation"])
        prior = await self.db.fetchone("SELECT state FROM mw_operation_receipts WHERE job_id=? AND kind='resource.unlock' LIMIT 1", (execution.claim.job_id,))
        if not reconcile and (prior is None or prior["state"] == "prepared"):
            if now >= proof["expires_at_ms"]:
                raise MediaWorkflowError("HDHIVE_QUOTE_EXPIRED", "HDHive 价格授权已过期")
            if hit.access_state == "locked":
                await adapter.check_manual_quote(hit, args["cost"])
            elif await adapter.account_key() != hit.source_ref.get("source_account_key"):
                raise MediaWorkflowError("SOURCE_ACCOUNT_CHANGED", "HDHive 来源账号已变化")
        enable_rapid, providers = self._policy(config)
        return await self.resource_access.resolve(
            execution.claim,
            hit,
            adapter=adapter,
            budget=UnlockBudget(enabled=True, max_points_per_run=args["cost"], max_unlocks_per_run=1),
            owner_ref=LIBRARY_OWNER,
            enable_rapid=enable_rapid,
            allowed_providers=providers,
        )

    async def handle(self, execution: JobExecution) -> JobOutcome:
        try:
            ready = await self._resolve(execution, reconcile=False)
        except MediaWorkflowError as exc:
            if exc.code == _UNKNOWN:
                pending = await self.jobs.has_unresolved(execution.claim)
                return JobOutcome("reconciling" if pending else "waiting_review", code=exc.code)
            raise
        if ready.access_state != "ready" or not ready.secret_ref:
            return JobOutcome("waiting_review", code="HDHIVE_RESOURCE_UNAVAILABLE")
        await self.jobs.checkpoint(execution.claim, _RESULT_STEP, {"state": "confirmed", "secret_ref": ready.secret_ref})
        return JobOutcome("succeeded", {"source": "re0", "resource_kind": ready.resource_kind, "provider_id": ready.provider_id})

    async def control(self, execution: JobExecution) -> JobOutcome:
        claim = execution.claim
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, claim)
        cancelled = job["cancel_requested_at_ms"] is not None
        if not await self.jobs.has_unresolved(claim):
            return JobOutcome("cancelled" if cancelled else "queued")
        try:
            await self._resolve(execution, reconcile=True)
        except MediaWorkflowError as exc:
            if exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                raise
            now = self.jobs.clock()
            if exc.code != _UNKNOWN or now - job["created_at_ms"] >= 15 * 60_000:
                return JobOutcome("waiting_review", code=exc.code)
            return JobOutcome("reconciling", available_at_ms=now + 10_000, code=_UNKNOWN)
        return JobOutcome("cancelled" if cancelled else "queued")

    async def result(self, actor: MediaActor, *, chat_id: int, job_id: str) -> dict:
        scope = _actor_scope(actor, chat_id)
        job = await self.db.fetchone(
            """SELECT j.state,j.error_code,s.checkpoint_json FROM mw_jobs j
               LEFT JOIN mw_job_steps s ON s.job_id=j.job_id AND s.step_key=?
               WHERE j.job_id=? AND j.kind=? AND j.owner_key=? AND j.actor_key=? AND json_extract(j.input_json,'$.scope')=?""",
            (_RESULT_STEP, job_id, _KIND, LIBRARY_OWNER, actor.key, scope),
        )
        if job is None:
            raise MediaWorkflowError("NOT_FOUND", "HDHive 任务不属于当前会话")
        result = {"state": job["state"], "code": job["error_code"]}
        if job["state"] == "succeeded" and job["checkpoint_json"]:
            ref = json.loads(job["checkpoint_json"])["secret_ref"]
            sealed = await self.secrets.get(ref, purpose=_SECRET_PURPOSE, owner_ref=LIBRARY_OWNER, now_ms=self.jobs.clock())
            result.update({"url": sealed.get("url"), "password": sealed.get("password")})
        return result
