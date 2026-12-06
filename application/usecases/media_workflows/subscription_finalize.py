"""Settle a subscription run: what it received, its delivery and item records, lifecycle, checkpoint and result event."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from application.usecases.media_workflows.subscription_steps import _episode_set, _wanted_files, attempt_phase
from domain.media_workflows.library import EpisodeKey
from domain.media_workflows.states import TERMINAL_JOB_STATES
from services.media_workflows.config import MediaConfig
from services.media_workflows.db import Db
from services.media_workflows.jobs.registry import JobOutcome
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.subscriptions import SubscriptionStore, json_value
from services.media_workflows.subscriptions.checkpoints import subscription_step_key

if TYPE_CHECKING:
    from services.media_workflows.stores.outbox import OutboxStore


def summarize_run(*, verified: int, artifacts: int, required_artifacts: int, failed: int, unknown: int) -> str:
    if unknown:
        return "reconciling"
    if artifacts < required_artifacts or failed:
        return "partial_success" if verified or artifacts else "failed"
    return "succeeded"


class _RunSummary(NamedTuple):
    state: str
    outcome: str
    code: str | None
    result: dict


def _search_gaps(search: dict | None) -> tuple[bool, bool]:
    """(no source answered, the search did not finish). One failed source among working ones is a warning, not a failed round."""
    if not search:
        return False, False
    unavailable = search["search_status"] not in {"success", "partial"}
    unfinished = search["search_status"] == "partial" or search["selection_status"] != "complete" or bool(search["truncated"])
    return unavailable, not unavailable and unfinished


def _run_summary(inventory, demand, search, strm, flags, received) -> _RunSummary:
    verified = set(inventory.satisfying) & demand.wanted
    failed = flags.get("transfer_failures", 0) if demand.missing else 0
    search_unavailable, search_unfinished = _search_gaps(search)
    outcome = "complete" if demand.completion == "complete" else "updated" if received or strm["changed"] else "no_update"
    code = None
    state = summarize_run(
        verified=len(verified),
        artifacts=strm["committed"],
        required_artifacts=strm["required"],
        failed=failed,
        unknown=0,
    )
    if failed:
        outcome, code = "acquisition_failed", flags.get("failure_code") or "TRANSFER_VERIFICATION_FAILED"
    elif search_unavailable and demand.missing:
        state, outcome, code = ("partial_success" if verified else "failed"), "search_incomplete", "SEARCH_INCOMPLETE"
    elif demand.missing & inventory.unknown:
        state, outcome, code = "waiting_review", "inventory_review_required", "TRANSFER_VERIFICATION_FAILED"
    elif not demand.wanted and demand.waiting:
        outcome = "waiting_episodes"
    elif strm["committed"] < strm["required"]:
        code = strm.get("error_code") or "STRM_MAPPING_PENDING"
    result = {
        "outcome": outcome,
        "completion": demand.completion,
        "verified_files": len(_wanted_files(inventory.satisfying, demand.wanted)),
        "committed_artifacts": strm["committed"],
        "counts": {
            "wanted": len(demand.wanted),
            "verified": len(verified),
            "waiting": len(demand.waiting),
            "unknown": len(inventory.unknown),
            "missing": len(demand.missing),
            "failed": failed,
        },
        **({"search": search} if search else {}),
        # The next scheduled round searches again; the source outcomes are in result.search.
        **({"warnings": [{"code": "SEARCH_INCOMPLETE"}]} if search_unfinished and demand.missing else {}),
    }
    return _RunSummary(state, outcome, code, result)


def _next_lifecycle(item, row, inventory, demand, strm, *, scoped: bool, upgrading: bool) -> str:
    """``paused`` once the policy's stop condition holds; otherwise the current lifecycle.

    Scoped re-searches never change it, and neither does completion while upgrades are on: those rounds keep looking for better versions.
    """
    if scoped or upgrading:
        return row["lifecycle"]
    done = strm["committed"] == strm["required"] and (
        demand.completion == "complete"
        and item["policy"]["pause_when_complete"]
        or not item["policy"]["continue_ongoing"]
        and demand.completion != "unknown"
        and bool(demand.wanted)
        and not demand.missing
        and not inventory.unknown
    )
    return "paused" if done else row["lifecycle"]


class SubscriptionFinalize:
    """Finalize steps of :class:`SubscriptionPipeline`; the pipeline provides the stores."""

    db: Db
    jobs: JobStore
    store: SubscriptionStore
    outbox: OutboxStore

    async def _received_files(self, execution, inventory, initial, *, all_attempts=False) -> dict[EpisodeKey, dict]:
        # Reviews rescan the root, but the transfer baseline is the start of the attempt.
        key = subscription_step_key("inventory", execution.claim.attempt_no, {})
        original = next((step["checkpoint"] for step in execution.job["steps"] if step["key"] == key), initial)
        missing_before = inventory.satisfying.keys() if all_attempts else inventory.satisfying.keys() - _episode_set(original["verified"])
        if not missing_before:
            return {}
        # Confirmation events order the child's receipt relative to the parent's retry,
        # even if both occur in the same millisecond or an older child is reattached.
        receipts = await self.db.fetchall(
            """SELECT json_extract(r.receipt_json,'$.target.binding_id'),json_extract(r.receipt_json,'$.target.file_id'),
                      json_extract(r.receipt_json,'$.target.size'),lower(json_extract(r.receipt_json,'$.target.sha1')),r.updated_at_ms
               FROM mw_operation_receipts r JOIN mw_jobs j USING(job_id)
               WHERE (j.job_id=? OR j.parent_job_id=?) AND r.state='confirmed'
                 AND (r.kind='transfer.promote' OR r.kind='rapid.transfer' AND json_extract(r.receipt_json,'$.state')='verified')
                 AND json_type(r.receipt_json,'$.target')='object'
                 AND (?=1 OR EXISTS (
                     SELECT 1 FROM mw_job_events e WHERE e.job_id=r.job_id AND e.operation_key=r.operation_key AND e.event_type='operation.updated'
                       AND json_extract(e.payload_json,'$.state')='confirmed'
                       AND e.event_id>(SELECT min(event_id) FROM mw_job_events WHERE job_id=? AND attempt_no=?)))""",
            (
                execution.claim.job_id,
                execution.claim.job_id,
                1 if all_attempts else execution.claim.attempt_no,
                execution.claim.job_id,
                execution.claim.attempt_no,
            ),
        )
        targets = {tuple(row[:4]): row[4] for row in receipts}
        received = {}
        for episode in missing_before:
            file = inventory.satisfying[episode]
            identity = (file["binding_id"], file["file_id"], file["size"], (file["sha1"] or "").lower())
            if identity in targets:
                received[episode] = {**file, "received_at_ms": targets[identity]}
        return received

    async def _finalize(self, execution, item, inventory, known, demand, search, strm, flags, received) -> JobOutcome:
        delivered = await self._received_files(execution, inventory, {"verified": []}, all_attempts=True) if execution.claim.attempt_no > 1 else received
        summary = _run_summary(inventory, demand, search, strm, flags, received)
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
            row = await self.store.get(item["subscription_id"], item["owner_key"], tx=tx)
            from application.usecases.media_workflows.subscription_lifecycle import assert_claimable_in

            await assert_claimable_in(tx, item["subscription_id"], inventory.satisfying.values(), set(strm["files"].values()))
            await self.store.record_delivery_in(tx, item["subscription_id"], delivered, strm["files"])
            if row["revision"] == item["revision"]:
                await self._update_subscription_in(tx, execution, item, row, inventory, known, demand, strm, delivered, summary.state)
            await self.jobs.checkpoint_in(
                tx,
                execution.claim,
                attempt_phase(execution, "finalize"),
                {
                    "state": "confirmed" if summary.state in TERMINAL_JOB_STATES else "waiting",
                    "job_state": summary.state,
                    "result": summary.result,
                    "code": summary.code,
                },
            )
            await tx.execute("UPDATE mw_jobs SET result_json=? WHERE job_id=?", (json_value(summary.result), job["job_id"]))
            await self._announce_in(tx, execution, job, item, demand, search, strm, received, summary)
        return JobOutcome(summary.state, summary.result, code=summary.code)

    async def _update_subscription_in(self, tx, execution, item, row, inventory, known, demand, strm, delivered, state) -> None:
        """Apply the run to an unchanged subscription: clean up replaced versions, rewrite its items, then its completion and lifecycle."""
        cleanup = MediaConfig.model_validate(execution.job["config_snapshot"]).subscription_defaults.cleanup
        upgrade = (cleanup.upgrade_cloud_for(item["target"]["binding_id"]), cleanup.upgrade_strm_for(item["target"]["binding_id"]))
        refetch = execution.job["input"].get("refetch")
        replacing = bool(refetch and refetch.get("replace_existing"))
        if delivered and state == "succeeded" and (any(upgrade) or replacing):
            await self._clean_up_replaced_in(tx, execution, item, inventory, strm, delivered, upgrade, refetch)
        scoped = execution.job["input"].get("refetch") is not None
        await self._save_items(tx, item, inventory, known, demand, strm["files"], scoped=scoped)
        lifecycle = _next_lifecycle(item, row, inventory, demand, strm, scoped=scoped, upgrading=any(upgrade))
        await tx.execute(
            """UPDATE mw_subscriptions SET completion=?,lifecycle=?,revision=revision+(lifecycle<>?),updated_at_ms=?
               WHERE subscription_id=?""",
            (row["completion"] if scoped else demand.completion, lifecycle, lifecycle, self.jobs.clock(), item["subscription_id"]),
        )
        if lifecycle == "paused":
            await tx.execute(
                "UPDATE mw_schedules SET enabled=0,revision=revision+1 WHERE subject_type='subscription' AND subject_id=? AND enabled=1",
                (item["subscription_id"],),
            )

    async def _clean_up_replaced_in(self, tx, execution, item, inventory, strm, delivered, upgrade, refetch) -> None:
        """Freeze a cleanup of the versions this run's deliveries replace and queue it as a child job."""
        from application.usecases.media_workflows.subscription_lifecycle import enqueue_cleanup, freeze_cleanup

        upgrade_cloud, upgrade_strm = upgrade
        replacing = bool(refetch and refetch.get("replace_existing"))
        replacements = {
            (key.season, key.episode): {**file, "required_artifact_id": strm["files"].get(file["file_id"])}
            for key, file in delivered.items()
            if not item["policy"]["generate_strm"] or file["file_id"] in strm["files"]
        }
        eligible_file_ids = set(refetch["excluded_file_ids"]) if replacing else None
        if not refetch:
            # A file can still serve episodes absent from its historical delivery rows.
            retained = {file["file_id"] for file in inventory.satisfying.values()}
            previous = await tx.fetchall(
                "SELECT DISTINCT file_id FROM mw_subscription_deliveries WHERE subscription_id=? AND binding_id=?",
                (item["subscription_id"], item["target"]["binding_id"]),
            )
            eligible_file_ids = {delivery["file_id"] for delivery in previous} - retained
        manifest = await freeze_cleanup(
            tx,
            item,
            cloud=upgrade_cloud or replacing,
            strm=upgrade_strm or replacing,
            replacements=replacements,
            replace_equal=replacing,
            eligible_file_ids=eligible_file_ids,
            strm_profile=execution.job["input"].get("target_snapshot", {}).get("strm_profile"),
            strm_suffix=".refetch-" + execution.claim.job_id if replacing or item.get("upgrade_baseline") else None,
            refetch_job_id=execution.claim.job_id,
        )
        if manifest["actions"] or manifest.get("restores"):
            await enqueue_cleanup(
                tx,
                self.jobs,
                execution.context,
                execution.job["config_revision"],
                manifest,
                dedupe=f"upgrade:{execution.claim.job_id}:{execution.claim.attempt_no}",
                parent=execution.claim.job_id,
            )

    async def _announce_in(self, tx, execution, job, item, demand, search, strm, received, summary: _RunSummary) -> None:
        """Append the run's ``subscription.updated`` event once per attempt, with its Emby refresh and notification."""
        state, outcome, code = summary.state, summary.outcome, summary.code
        failed_run = state == "failed" or state == "partial_success" and code is not None
        prior_event = await tx.fetchone(
            """SELECT 1 FROM mw_job_events WHERE job_id=? AND event_type='subscription.updated'
               AND (attempt_no=? OR (?=0 AND coalesce(json_extract(payload_json,'$.kind'),'')<>'media.subscription.failed'))""",
            (job["job_id"], execution.claim.attempt_no, int(failed_run)),
        )
        if state not in TERMINAL_JOB_STATES or prior_event or not (received or strm["changed"] or failed_run):
            return
        saved_files = _wanted_files(received, demand.wanted)
        counts = {**summary.result["counts"], "saved_files": len(saved_files), "saved_bytes": sum(file["size"] for file in saved_files.values())}
        if search:
            counts["hits"] = search["counts"]["hits"]
        if item["policy"]["generate_strm"]:
            counts.update(changed=strm["changed"], artifacts=strm["committed"])
        event = await self.jobs.events.append_in(
            tx,
            "subscription.updated",
            context=execution.context,
            owner_key=item["owner_key"],
            subscription_id=item["subscription_id"],
            job_id=job["job_id"],
            attempt_no=execution.claim.attempt_no,
            payload={
                "outcome": outcome,
                "counts": counts,
                **({"kind": "media.subscription.failed", "job_state": state} if failed_run else {}),
            },
            now_ms=self.jobs.clock(),
        )
        postprocess = item["policy"]["postprocess"]
        for switch, dispatch in (("emby_refresh", "emby.refresh"), ("notify", "notify")):
            if postprocess[switch] and (dispatch == "notify" or received or strm["changed"]):
                await self.outbox.enqueue_in(
                    tx,
                    source_event_id=event["event_id"],
                    owner_key=item["owner_key"],
                    kind=dispatch,
                    job_id=job["job_id"],
                    subscription_id=item["subscription_id"],
                    payload={
                        "title": item["title"],
                        "outcome": outcome,
                        "counts": counts,
                        "saved_episodes": sorted((ep.season, ep.episode) for ep in received if ep.media_type == "tv"),
                        **({"kind": "media.subscription.failed", "job_state": state, "error_code": code} if failed_run else {}),
                    },
                )

    async def _save_items(self, tx, item, inventory, known, demand, artifacts, *, scoped=False):
        if not scoped:
            await tx.execute("DELETE FROM mw_subscription_items WHERE subscription_id=?", (item["subscription_id"],))
        now = self.jobs.clock()
        for episode in demand.wanted | demand.waiting:
            verified = inventory.satisfying.get(episode) if episode in demand.wanted else None
            if verified:
                acquisition = "verified"
            elif episode in demand.waiting:
                acquisition = "waiting"
            else:
                acquisition = "unknown" if episode in inventory.unknown else "wanted"
            link = artifacts.get(verified["file_id"]) if verified else None
            if scoped and verified is None:
                continue
            artifact = "not_requested" if not item["policy"]["generate_strm"] else "committed" if link else "pending"
            await tx.execute(
                """INSERT INTO mw_subscription_items(subscription_id,season,episode,expected_air_at_ms,acquisition_state,artifact_state,
                   binding_id,file_id,artifact_id,verified_at_ms) VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(subscription_id,season,episode) DO UPDATE SET expected_air_at_ms=excluded.expected_air_at_ms,
                   acquisition_state=excluded.acquisition_state,artifact_state=excluded.artifact_state,binding_id=excluded.binding_id,
                   file_id=excluded.file_id,artifact_id=excluded.artifact_id,verified_at_ms=excluded.verified_at_ms""",
                (
                    item["subscription_id"],
                    episode.season,
                    episode.episode,
                    known[episode],
                    acquisition,
                    artifact,
                    verified["binding_id"] if verified else None,
                    verified["file_id"] if verified else None,
                    link,
                    now if verified else None,
                ),
            )
