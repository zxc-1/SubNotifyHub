"""Reserve a known unlock cost and reconcile ambiguous provider responses without spending again."""

import json
from dataclasses import replace
from hashlib import sha256
from typing import Protocol

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobClaim, ResourceHit
from ports.media_workflows.resource_access import ResourceAccessPort
from services.media_workflows.config import UnlockBudget
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.secrets import SecretsStore


class UnlockAdapter(ResourceAccessPort, Protocol):
    async def account_key(self) -> str: ...
    async def lookup(self, hit: ResourceHit) -> ResourceHit | None: ...


def _permitted(hit: ResourceHit, enable_rapid: bool, providers, target_provider="pan115") -> None:
    if hit.resource_kind == "magnet" and hit.provider_id is None and target_provider == "pan115":
        return
    if (
        hit.resource_kind != "share"
        or hit.provider_id not in providers
        or hit.provider_id != target_provider
        and (not enable_rapid or target_provider != "pan115")
    ):
        raise MediaWorkflowError("POLICY_FILTERED", "资源类型或网盘不在允许范围内")


def _unknown() -> MediaWorkflowError:
    return MediaWorkflowError("UNLOCK_OUTCOME_UNKNOWN", "解锁结果尚待来源核验")


async def _unlock_subject(hit: ResourceHit, adapter: UnlockAdapter) -> tuple[str, str, str]:
    """Return (source, resource, account) of a locked hit whose source account can be verified."""
    resource = hit.source_ref.get("resource_id")
    source = hit.provenance[0].source_id if hit.provenance else None
    if hit.access_state != "locked" or source not in {"re0", "dian115"} or not isinstance(resource, str) or not resource:
        raise MediaWorkflowError("UNLOCK_NOT_SUPPORTED", "资源缺少可核验的来源身份")
    account = await adapter.account_key()
    if not account or hit.source_ref.get("source_account_key", account) != account:
        raise MediaWorkflowError("SOURCE_ACCOUNT_CHANGED", "来源账号身份无法核验")
    return source, resource, account


def _unlock_identity(source: str, account: str, resource: str) -> tuple[str, str, str]:
    scope = sha256(json.dumps([source, account], separators=(",", ":")).encode()).hexdigest()
    resource_key = sha256(json.dumps([source, resource], separators=(",", ":")).encode()).hexdigest()
    key = "unlock:" + sha256(f"{scope}/{resource_key}".encode()).hexdigest()
    return scope, resource_key, key


class ResourceAccessService:
    def __init__(self, jobs: JobStore, receipts: ReceiptStore, secrets: SecretsStore):
        self.jobs, self.receipts, self.secrets = jobs, receipts, secrets
        self.db = receipts.db

    async def resolve(
        self,
        claim: JobClaim,
        hit: ResourceHit,
        *,
        adapter: UnlockAdapter,
        budget: UnlockBudget,
        owner_ref: str,
        enable_rapid: bool,
        allowed_providers,
        preview: bool = False,
        target_provider: str = "pan115",
    ) -> ResourceHit:
        _permitted(hit, enable_rapid, allowed_providers, target_provider)
        if hit.access_state == "ready" or preview:
            return hit
        source, resource, account = await _unlock_subject(hit, adapter)
        scope, resource_key, key = _unlock_identity(source, account, resource)
        intent = {"source_id": source, "account": scope, "resource": resource_key, "cost": hit.source_ref.get("estimated_unlock_cost")}
        job = await self.jobs.execution_details(claim)
        if job["owner_key"] != owner_ref:
            raise MediaWorkflowError("NOT_FOUND", "资源不在当前媒体库")
        old = await self.receipts.get(key)
        if old and old["state"] == "confirmed":
            return await self._cached(hit, key, old, owner_ref, enable_rapid, allowed_providers, target_provider)
        await self._assert_no_foreign_unlock(resource_key, scope)
        observed = await adapter.lookup(hit)
        if observed is not None and observed.access_state == "ready":
            _permitted(observed, enable_rapid, allowed_providers, target_provider)
            if old and old["state"] in {"unknown", "dispatched"} and old["job_id"] == claim.job_id:
                await self._confirm(claim, key, observed, owner_ref)
            return observed
        if old and (old["state"] != "prepared" or old["job_id"] != claim.job_id):
            raise _unknown() if old["state"] in {"unknown", "dispatched", "prepared"} else MediaWorkflowError("UNLOCK_REJECTED", "来源已拒绝解锁")
        await self._reserve(claim, key, intent, budget)
        if await adapter.account_key() != account:
            raise MediaWorkflowError("SOURCE_ACCOUNT_CHANGED", "来源账号已变化")
        await self.receipts.mark_dispatched(claim, key)
        bound = replace(hit, source_ref={**hit.source_ref, "source_account_key": account})
        try:
            ready = await adapter.resolve(bound, key, intent["cost"])
            if ready.access_state != "ready" or not ready.secret_ref:
                raise _unknown()
            await self._confirm(claim, key, ready, owner_ref)
        except Exception as exc:
            if isinstance(exc, MediaWorkflowError) and exc.code == "UNLOCK_REJECTED":
                await self.receipts.reject(claim, key, exc.code)
                raise
            await self.receipts.mark_unknown(claim, key, "UNLOCK_OUTCOME_UNKNOWN")
            raise _unknown() from None
        _permitted(ready, enable_rapid, allowed_providers, target_provider)
        return ready

    async def _assert_no_foreign_unlock(self, resource_key: str, scope: str) -> None:
        if await self.db.fetchone(
            """SELECT 1 FROM mw_operation_receipts WHERE kind='resource.unlock'
            AND json_extract(intent_json,'$.resource')=? AND json_extract(intent_json,'$.account')<>?
            AND state IN ('dispatched','unknown') LIMIT 1""",
            (resource_key, scope),
        ):
            raise MediaWorkflowError("SOURCE_ACCOUNT_CHANGED", "原账号仍有待核验的解锁操作")

    async def reconcile(
        self,
        claim: JobClaim,
        hit: ResourceHit,
        *,
        adapter: UnlockAdapter,
        owner_ref: str,
        enable_rapid: bool,
        allowed_providers,
        target_provider: str = "pan115",
    ) -> ResourceHit | None:
        account = hit.source_ref.get("source_account_key")
        resource = hit.source_ref.get("resource_id")
        source = hit.provenance[0].source_id if hit.provenance else None
        if source not in {"re0", "dian115"} or not isinstance(account, str) or not account or not isinstance(resource, str) or not resource:
            return None
        _, _, key = _unlock_identity(source, account, resource)
        receipt = await self.receipts.get(key)
        if receipt is None or receipt["job_id"] != claim.job_id or receipt["state"] not in {"dispatched", "unknown", "confirmed"}:
            return None
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, claim)
            if job["owner_key"] != owner_ref:
                raise MediaWorkflowError("NOT_FOUND", "资源不在当前媒体库")
        _permitted(hit, enable_rapid, allowed_providers, target_provider)
        if await adapter.account_key() != account:
            raise MediaWorkflowError("SOURCE_ACCOUNT_CHANGED", "来源账号已变化")
        if receipt["state"] == "confirmed":
            return await self._cached(hit, key, receipt, owner_ref, enable_rapid, allowed_providers, target_provider)
        try:
            observed = await adapter.lookup(hit)
        except (OSError, TimeoutError):
            raise _unknown() from None
        if observed is None or observed.access_state != "ready" or not observed.secret_ref:
            raise _unknown()
        _permitted(observed, enable_rapid, allowed_providers, target_provider)
        await self._confirm(claim, key, observed, owner_ref)
        return observed

    async def _reserve(self, claim: JobClaim, key: str, intent: dict, budget: UnlockBudget) -> None:
        cost = intent["cost"]
        if not budget.enabled or type(cost) is not int or cost < 0:
            raise MediaWorkflowError("UNLOCK_BUDGET_REQUIRED", "解锁须有明确预算和已知积分")
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            old = await tx.fetchone("SELECT job_id,state,intent_json FROM mw_operation_receipts WHERE operation_key=?", (key,))
            if old:
                if old["job_id"] != claim.job_id or old["state"] != "prepared":
                    raise _unknown()
                if json.loads(old["intent_json"]) != intent:
                    raise MediaWorkflowError("UNLOCK_COST_CHANGED", "已预留的解锁成本有变化")
                return
            used = await tx.fetchone(
                """SELECT count(*),coalesce(sum(json_extract(intent_json,'$.cost')),0)
                FROM mw_operation_receipts WHERE kind='resource.unlock' AND json_extract(intent_json,'$.account')=?
                AND state<>'rejected' AND (job_id=? OR state IN ('prepared','dispatched','unknown'))""",
                (intent["account"], claim.job_id),
            )
            if used[0] + 1 > budget.max_unlocks_per_run or used[1] + cost > budget.max_points_per_run:
                raise MediaWorkflowError("UNLOCK_BUDGET_EXCEEDED", "解锁次数或积分超过预算")
            digest = sha256(json.dumps(intent, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            await self.jobs.checkpoint_in(tx, claim, key, {"state": "running"})
            await self.receipts.prepare_in(tx, key, claim.job_id, key, "resource.unlock", intent, digest)

    async def _confirm(self, claim: JobClaim, key: str, ready: ResourceHit, owner: str) -> None:
        now = self.jobs.clock()
        payload = await self.secrets.get(ready.secret_ref, purpose="share_access", owner_ref=owner, now_ms=now)
        # Source/tracker data stays inside the encrypted scope even when a later job reuses a confirmed receipt.
        ref = await self.secrets.put(
            {"access": payload, "source_ref": ready.source_ref, "resource_kind": ready.resource_kind, "provider_id": ready.provider_id},
            purpose="share_access",
            owner_ref=key,
            created_at_ms=now,
        )
        await self.receipts.confirm(claim, key, {"secret_ref": ref})

    async def _cached(self, hit, key, old, owner, enable_rapid, providers, target_provider):
        now = self.jobs.clock()
        sealed = await self.secrets.get(old["receipt"]["secret_ref"], purpose="share_access", owner_ref=key, now_ms=now)
        ready = replace(hit, access_state="ready", resource_kind=sealed["resource_kind"], provider_id=sealed["provider_id"], source_ref=sealed["source_ref"])
        _permitted(ready, enable_rapid, providers, target_provider)
        ref = await self.secrets.put(sealed["access"], purpose="share_access", owner_ref=owner, created_at_ms=now)
        return replace(ready, secret_ref=ref)
