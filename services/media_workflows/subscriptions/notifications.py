"""Queue one failure delivery in the transaction that makes a run terminal."""

import json

from services.media_workflows.stores.outbox import OutboxStore


async def failed_run_in(outbox: OutboxStore, tx, events, row, context, now):
    item = json.loads(row["input_json"]).get("subscription", {})
    if not item.get("policy", {}).get("postprocess", {}).get("notify"):
        return
    subscription_id = item.get("subscription_id")
    if not await tx.fetchone("SELECT 1 FROM mw_subscriptions WHERE subscription_id=? AND owner_key=?", (subscription_id, row["owner_key"])):
        return
    if await tx.fetchone(
        "SELECT 1 FROM mw_job_events WHERE job_id=? AND attempt_no=? AND event_type='subscription.updated'",
        (row["job_id"], row["attempt_no"]),
    ):
        return
    payload = {
        "kind": "media.subscription.failed",
        "title": item["title"],
        "outcome": "failed",
        "error_code": row["error_code"] or "SUBSCRIPTION_FAILED",
        "counts": {"failed": 1},
    }
    event = await events.append_in(
        tx,
        "subscription.updated",
        context=context,
        owner_key=row["owner_key"],
        subscription_id=subscription_id,
        job_id=row["job_id"],
        attempt_no=row["attempt_no"],
        payload=payload,
        now_ms=now,
        code=payload["error_code"],
        level="ERROR",
    )
    await outbox.enqueue_in(
        tx,
        source_event_id=event["event_id"],
        owner_key=row["owner_key"],
        kind="notify",
        job_id=row["job_id"],
        subscription_id=subscription_id,
        payload=payload,
    )
