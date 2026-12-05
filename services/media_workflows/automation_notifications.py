"""Enqueue automatic-task notifications in the terminal job transaction."""

import json


async def automation_finished_in(outbox, tx, events, row, context, now):
    definition = json.loads(row["input_json"])["definition"]
    if not definition["notify"]:
        return
    result = json.loads(row["result_json"]) if row["result_json"] else {}
    payload = {
        "kind": "media.automation.finished",
        "title": definition["name"],
        "state": row["state"],
        "error_code": row["error_code"],
        "counts": result.get("counts", {}),
        "sources": result.get("sources", {}),
    }
    event = await events.append_in(
        tx,
        "log.recorded",
        context=context,
        owner_key=row["owner_key"],
        job_id=row["job_id"],
        attempt_no=row["attempt_no"],
        payload={"message": "自动媒体任务已结束", "state": row["state"]},
        now_ms=now,
    )
    await outbox.enqueue_in(tx, source_event_id=event["event_id"], owner_key=row["owner_key"], kind="notify", job_id=row["job_id"], payload=payload)
