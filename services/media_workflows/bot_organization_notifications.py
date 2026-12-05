"""Persist acknowledgements and completion replies for an admitted Telegram chat."""

import json

from ports.notification_delivery import NotificationContent

_ACTIONS = {"organize": "整理入库", "generate_strm": "生成分享 STRM", "subscribe_and_organize": "订阅并整理"}
_STATES = {"succeeded": "已完成", "partial_success": "部分完成", "failed": "失败", "cancelled": "已取消"}


def prepare_bot_notification(event, notifier):
    payload = event.payload
    state = _STATES.get(payload.get("state"), "已入队" if payload["phase"] == "queued" else "已开始")
    text = f"{_ACTIONS[payload['action']]}{state}。任务 {event.job_id}"
    if payload.get("error_code"):
        text += f"（{payload['error_code']}）"
    content = NotificationContent(event.event_id, "", text)
    return notifier.prepare(content, (notifier.reply_channel(payload["chat_id"]),))


async def reply_in(outbox, tx, events, job_id, owner, context, attempt, body, phase, *, state=None, code=None):
    if phase != "finished" and body["silent_mode"]:
        return
    event = await events.append_in(
        tx, "log.recorded", context=context, owner_key=owner, job_id=job_id, attempt_no=attempt, payload={"message": f"Bot 整理任务 {phase}"}
    )
    await outbox.enqueue_in(
        tx,
        source_event_id=event["event_id"],
        owner_key=owner,
        kind="notify",
        job_id=job_id,
        payload={"kind": "media.bot_organization", "chat_id": body["chat_id"], "action": body["action"], "phase": phase, "state": state, "error_code": code},
    )


async def bot_finished_in(outbox, tx, events, row, context, now):
    body = json.loads(row["input_json"])
    result = json.loads(row["result_json"] or "{}")
    body["action"] = result.get("action") or body["action"]
    await reply_in(
        outbox, tx, events, row["job_id"], row["owner_key"], context, row["attempt_no"], body, "finished", state=row["state"], code=row["error_code"]
    )
