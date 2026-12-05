"""Freeze completion notifications in the transaction that completes the command job."""

import json

from services.media_workflows.stores.events import clean_event_text


async def command_finished_in(outbox, tx, events, row, context, now):
    task = json.loads(row["input_json"])
    if not task.get("notify_enabled"):
        return
    result = json.loads(row["result_json"] or "{}")
    payload = {
        "kind": "media.telegram_command.finished",
        "title": clean_event_text(task["name"]),
        "bot_username": clean_event_text(task["bot_username"]),
        "command": clean_event_text(task["command"]),
        "response_received": clean_event_text(result["response_received"]) if isinstance(result.get("response_received"), str) else None,
        "state": row["state"],
        "error_code": row["error_code"],
    }
    event = await events.append_in(
        tx,
        "log.recorded",
        context=context,
        owner_key=row["owner_key"],
        job_id=row["job_id"],
        attempt_no=row["attempt_no"],
        payload={"message": "TG 指令任务已结束", "state": row["state"]},
        now_ms=now,
    )
    await outbox.enqueue_in(tx, source_event_id=event["event_id"], owner_key=row["owner_key"], kind="notify", job_id=row["job_id"], payload=payload)
