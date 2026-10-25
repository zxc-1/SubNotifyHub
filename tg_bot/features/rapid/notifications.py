from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import asdict, dataclass
from typing import Any

from core.bool_flags import parse_bool_flag
from services.netdisk_rapid.credentials import RapidCredentialStore

_KIND = "tg_rapid_notification"
_LOG = logging.getLogger(__name__)


@dataclass
class NotificationTicket:
    store: RapidCredentialStore
    key: str
    record: dict[str, Any]


def _store(facade: Any) -> RapidCredentialStore | None:
    store = getattr(getattr(facade, "task_service", None), "store", None)
    return RapidCredentialStore(store) if store is not None else None


def _bot_key(settings: Any) -> str:
    token = str(getattr(settings, "TG_BOT_TOKEN", "") or "").strip()
    return hashlib.sha256(token.encode()).hexdigest()[:16] if token else ""


async def prepare_notification(facade: Any, settings: Any, kind: str, context: Any) -> NotificationTicket | None:
    store = _store(facade)
    if store is None:
        return None
    bot_key = _bot_key(settings)
    subject = str(getattr(context, "task_id", None) or getattr(context, "batch_id", None) or ",".join(context.task_ids))
    runtime_store = store.rapid_store
    if kind == "batch":
        record = await runtime_store.get_batch(context.batch_id)
        run = str(record.run_no) if record else "1"
    else:
        ids = (context.task_id,) if kind == "task" else context.task_ids
        records = [await runtime_store.get_task(task_id) for task_id in ids]
        run = ",".join(str(record.run_no) if record else "1" for record in records)
    key = f"{bot_key}:{context.chat_id}:{kind}:{subject}:{run}"
    current = await store._get(_KIND, key)
    data = asdict(context)
    if "task_ids" in data:
        data["task_ids"] = list(data["task_ids"])
    if current is not None:
        return NotificationTicket(store, key, current)
    record = {"kind": kind, "context": data, "bot_key": bot_key, "phase": "pending", "nonce": uuid.uuid4().hex, "run": run}
    if not await store._compare_and_update({(_KIND, key): current}, {(_KIND, key): record}):
        raise RuntimeError("Rapid notification changed while scheduling")
    return NotificationTicket(store, key, record)


async def deliver_notification(ticket: NotificationTicket, send, chat_id: int, text: str, *, reply_markup: Any = None) -> None:
    if ticket.record.get("phase") != "pending":
        return
    sending = {**ticket.record, "phase": "sending"}
    if not await ticket.store._compare_and_update({(_KIND, ticket.key): ticket.record}, {(_KIND, ticket.key): sending}):
        return
    try:
        message_id = await send(chat_id, text, reply_markup=reply_markup)
    except Exception:
        await ticket.store._compare_and_update({(_KIND, ticket.key): sending}, {(_KIND, ticket.key): {**sending, "phase": "unknown"}})
        raise
    result = {**sending, "phase": "delivered" if message_id else "unknown", "message_id": message_id}
    await ticket.store._compare_and_update({(_KIND, ticket.key): sending}, {(_KIND, ticket.key): result})
    if not message_id:
        _LOG.warning("Rapid notification has no Telegram receipt; automatic replay is disabled: %s", ticket.key)


async def notification_is_current(ticket: NotificationTicket) -> bool:
    data = ticket.record["context"]
    runtime = ticket.store.rapid_store
    if ticket.record["kind"] == "batch":
        record = await runtime.get_batch(data["batch_id"])
        run = str(record.run_no) if record else "missing"
    else:
        ids = [data["task_id"]] if ticket.record["kind"] == "task" else data["task_ids"]
        records = [await runtime.get_task(task_id) for task_id in ids]
        run = ",".join(str(record.run_no) if record else "missing" for record in records)
    if run == ticket.record.get("run", "1"):
        return True
    if (
        ticket.record.get("phase") == "pending"
        and ticket.record["kind"] != "batch"
        and await _only_automatic_resumes(ticket.store, records, ticket.record.get("run", "1"))
    ):
        return await _follow_resumed_run(ticket, run)
    await ticket.store._compare_and_update({(_KIND, ticket.key): ticket.record}, {(_KIND, ticket.key): {**ticket.record, "phase": "superseded"}})
    return False


async def _only_automatic_resumes(store: RapidCredentialStore, records: list, previous_run: str) -> bool:
    previous = previous_run.split(",")
    if len(previous) != len(records) or any(not value.isdecimal() for value in previous):
        return False
    for task, value in zip(records, previous, strict=True):
        if task is None or task.run_no < int(value):
            return False
        if task.run_no == int(value):
            continue
        for run_no in range(int(value) + 1, task.run_no + 1):
            origin = await store._get("task_automatic_resume", f"{task.task_id}:{run_no}")
            if origin != {"previous_run": run_no - 1, "run_no": run_no}:
                return False
    return True


async def _follow_resumed_run(ticket: NotificationTicket, run: str) -> bool:
    key = f"{ticket.key.rsplit(':', 1)[0]}:{run}"
    current = await ticket.store._get(_KIND, key)
    following = current or {**ticket.record, "run": run, "nonce": uuid.uuid4().hex}
    expected = {(_KIND, ticket.key): ticket.record, (_KIND, key): current}
    updates = {(_KIND, ticket.key): {**ticket.record, "phase": "superseded"}, (_KIND, key): following}
    if not await ticket.store._compare_and_update(expected, updates):
        return False
    ticket.key, ticket.record = key, following
    return following.get("phase") == "pending"


def authorized_notification_token(ticket: NotificationTicket, settings: Any) -> str | None:
    if not parse_bool_flag(getattr(settings, "TG_BOT_INBOUND_ENABLED", False)) or ticket.record.get("bot_key") != _bot_key(settings):
        return None
    from tg_bot.app.auth import _normalize_allowed_chat_ids, normalize_allowed_user_ids

    chat_id = ticket.record["context"].get("chat_id")
    users = normalize_allowed_user_ids(getattr(settings, "TG_BOT_ALLOWED_USER_IDS", []))
    chats = _normalize_allowed_chat_ids(getattr(settings, "TG_BOT_ALLOWED_CHAT_IDS", []))
    if not users or type(chat_id) is not int or not (chat_id in users or chat_id < 0 and chat_id in chats):
        return None
    return str(getattr(settings, "TG_BOT_TOKEN", "") or "").strip() or None


async def pending_notifications(facade: Any, settings: Any) -> list[NotificationTicket]:
    store = _store(facade)
    if store is None or not _bot_key(settings) or not parse_bool_flag(getattr(settings, "TG_BOT_INBOUND_ENABLED", False)):
        return []
    tickets = []
    for key, record in await store._list(_KIND):
        if record.get("bot_key") != _bot_key(settings):
            continue
        ticket = NotificationTicket(store, key, record)
        if authorized_notification_token(ticket, settings) is None:
            continue
        if record.get("phase") == "sending":
            await store._compare_and_update({(_KIND, key): record}, {(_KIND, key): {**record, "phase": "unknown"}})
            _LOG.warning("Interrupted Rapid notification has an unknown receipt; automatic replay is disabled: %s", key)
        elif record.get("phase") == "pending" and await notification_is_current(ticket):
            tickets.append(ticket)
    return tickets


async def send_persistent_notification(ticket: NotificationTicket, settings_provider, send, chat_id: int, text: str, reply_markup: Any = None) -> None:
    if not await notification_is_current(ticket):
        return
    token = authorized_notification_token(ticket, settings_provider())
    if token is None:
        return

    async def once(chat_id: int, text: str, *, reply_markup: Any = None):
        return await send(chat_id, text, token=token, reply_markup=reply_markup)

    await deliver_notification(ticket, once, chat_id, text, reply_markup=reply_markup)


def watcher_config(kind: str, context: Any, watchers: tuple):
    if kind == "task":
        return watchers[0], "tg_rapid_watch", "watch_terminal", "task_id", context.task_id
    if kind == "batch":
        return watchers[1], "tg_rapid_batch_watch", "watch_batch_terminal", "batch_id", context.batch_id
    return watchers[2], "tg_rapid_multi_watch", "watch_multi_terminal", "task_id", context.task_ids[0]
