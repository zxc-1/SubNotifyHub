"""Freeze Emby deletion notices alongside their durable source events."""

import json
import re

_RESULTS = {"removed", "disabled", "shared", "unmanaged", "not_started"}
_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,79}\Z")


async def deletion_notice_in(outbox, tx, source, outcome, *, result=None, error_code=None):
    payload = {
        "kind": "media.emby_deletion.result",
        "outcome": outcome,
        "notification_type": "SYSTEM_WARNING" if outcome in {"unmapped", "failed"} else "SYSTEM_INFO",
    }
    if result:
        for target in ("strm", "cloud"):
            value = result.get(target)
            if isinstance(value, str) and value in _RESULTS:
                payload[target] = value
    if isinstance(error_code, str) and _CODE.fullmatch(error_code):
        payload["error_code"] = error_code
    await outbox.enqueue_in(tx, source_event_id=source["event_id"], owner_key=source["owner_key"], job_id=source["job_id"], kind="notify", payload=payload)


async def deletion_finished_in(outbox, tx, events, row, context, now):
    if row["state"] not in {"succeeded", "partial_success", "failed"}:
        return
    result = json.loads(row["result_json"] or "{}")
    if row["state"] != "succeeded":
        outcome, message = "failed", "Emby 删除同步未完成"
    elif result.get("cloud") == "unmanaged" and result.get("strm") == "disabled":
        outcome, message = "unmapped", "Emby 删除同步未找到受管映射"
    else:
        outcome, message = "succeeded", "Emby 删除同步已完成"
    source = await events.append_in(
        tx,
        "log.recorded",
        context=context,
        owner_key=row["owner_key"],
        job_id=row["job_id"],
        attempt_no=row["attempt_no"],
        payload={"message": message, "outcome": outcome},
        level="WARNING" if outcome in {"unmapped", "failed"} else "INFO",
        now_ms=now,
    )
    await deletion_notice_in(outbox, tx, source, outcome, result=result, error_code=row["error_code"])
