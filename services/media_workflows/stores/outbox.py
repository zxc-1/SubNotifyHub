"""Persist frozen delivery plans and fence each independently acknowledged part."""

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from uuid import uuid4

from domain.media_workflows.delivery import DeliveryEvent
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext
from ports.notification_delivery import ChannelReceipt, DeliveryPart, DeliveryPlan
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.stores.events import EventStore, timestamp, wall_time_ms

# The single-part Emby plan formerly stored one generic rejection for HTTP errors
# and discarded the reason when a retry was queued. Neither record proves a safe resend.
_OUTBOX_ROWS = """(
    SELECT o.*, CASE WHEN kind='emby.refresh' AND json_extract(receipt_json,'$.parts[0].channel')='emby' AND (
        (state='failed' AND json_extract(receipt_json,'$.parts[0].code')='EMBY_REFRESH_REJECTED'
            AND json_extract(receipt_json,'$.parts[0].http_status') IS NULL)
        OR (state='pending' AND attempt_count>0 AND json_extract(receipt_json,'$.parts[0].state')='pending'
            AND json_extract(receipt_json,'$.parts[0].retry_from_code') IS NULL)
    ) THEN 'unknown' ELSE state END AS effective_state FROM mw_outbox o
)"""


def _receipt_parts(row) -> list[dict]:
    parts = json.loads(row["receipt_json"] or "{}").get("parts", [])
    if row["state"] != row["effective_state"]:
        parts[0].update(state="unknown", code="EMBY_REFRESH_OUTCOME_UNKNOWN", retryable=False)
    return parts


async def outbox_state_counts(db: Db) -> dict[str, int]:
    rows = await db.fetchall(f"SELECT effective_state, COUNT(*) FROM {_OUTBOX_ROWS} GROUP BY effective_state")
    return dict(rows)


# A part refused before it was sent (429, unreachable) is resent automatically: after the wait the channel asked for, but
# no sooner than 30 s doubling up to 30 min, at most 12 times (about three and a half hours). After that it stays failed
# with a manual retry. A test push is never resent automatically; its first outcome is the test result.
AUTO_RETRY_LIMIT = 12
_AUTO_RETRY_FIRST_MS = 30_000
_AUTO_RETRY_LONGEST_MS = 30 * 60_000
_TEST_PUSH = "media.notification.test"


def notification_retry_allowed(state: str, receipt: dict | None) -> bool:
    return state == "rejected_before_send" and receipt is not None and receipt.get("retryable") is True


def _auto_retry_wait_ms(retries: int) -> int:
    return min(_AUTO_RETRY_LONGEST_MS, _AUTO_RETRY_FIRST_MS * 2**retries)


def _delivery_summary(row, parts: list[dict]) -> dict:
    state = row["effective_state"]
    return {
        "event_id": row["event_id"],
        "revision": row["revision"],
        "state": state,
        "counts": dict(Counter(part["state"] for part in parts)),
        "actions": {
            "retry": state in {"failed", "partial_success"} and any(notification_retry_allowed(part["state"], part) for part in parts),
            # The part may already have arrived; resending it is the operator's call and may show the message twice.
            "resend": any(part["state"] == "unknown" for part in parts),
        },
    }


async def job_postprocess_in(tx: SqlTransaction, job_ids: list[str]) -> dict[str, dict[str, list[dict]]]:
    summaries = {job_id: {"emby_refresh": [], "notify": []} for job_id in job_ids}
    if not job_ids:
        return summaries
    marks = ",".join("?" for _ in job_ids)
    rows = await tx.fetchall(
        f"""SELECT o.job_id,o.kind,o.event_id,o.revision,o.state,o.effective_state,o.receipt_json
            FROM mw_job_events e JOIN mw_jobs j ON j.job_id=e.job_id AND j.owner_key=e.owner_key
            JOIN {_OUTBOX_ROWS} o ON o.source_event_id=e.event_id AND o.job_id=e.job_id AND o.owner_key=e.owner_key
            WHERE e.job_id IN ({marks}) ORDER BY e.job_id,e.event_id,o.kind""",
        job_ids,
    )
    for row in rows:
        key = "emby_refresh" if row["kind"] == "emby.refresh" else "notify"
        summaries[row["job_id"]][key].append(_delivery_summary(row, _receipt_parts(row)))
    return summaries


def _dump(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _explaining_code(parts: list[dict]) -> str | None:
    """The code of a failed or uncertain part, else that of a part waiting for its automatic resend."""
    failed = next((p.get("code") for p in parts if p["state"] in {"unknown", "rejected_before_send"}), None)
    return failed or next((p["code"] for p in parts if p["state"] == "pending" and p.get("code")), None)


def _state(parts: list[dict]) -> str:
    states = {p["state"] for p in parts}
    if "unknown" in states:
        return "unknown"
    if "pending" in states:
        return "pending"
    if "rejected_before_send" in states:
        return "partial_success" if "sent" in states else "failed"
    return "sent" if "sent" in states else "skipped"


def _next_pending(parts: list[dict], now: int) -> tuple[dict | None, int]:
    available_by_channel = {}
    for part in parts:
        if part["state"] == "pending" or notification_retry_allowed(part["state"], part):
            channel = part["channel"]
            available_by_channel[channel] = max(available_by_channel.get(channel, now), part.get("retry_at_ms") or now)

    pending = min((p for p in parts if p["state"] == "pending"), key=lambda p: available_by_channel[p["channel"]], default=None)
    return (pending, available_by_channel[pending["channel"]]) if pending is not None else (None, now)


@dataclass(frozen=True, slots=True)
class DispatchClaim:
    event_id: str
    epoch: int
    worker: str
    part: DeliveryPart


class OutboxStore:
    def __init__(
        self, db: Db, *, events: EventStore | None = None, prepare: Callable[[DeliveryEvent], DeliveryPlan] | None = None, prepare_in=None, clock=wall_time_ms
    ):
        self.db = db
        self.events = events or EventStore(db)
        self.prepare = prepare
        self.prepare_in = prepare_in
        self.clock = clock

    async def enqueue_in(
        self,
        tx: SqlTransaction,
        *,
        source_event_id: int,
        owner_key: str,
        kind: str,
        payload: dict,
        job_id: str | None = None,
        subscription_id: str | None = None,
    ) -> str:
        source = await tx.fetchone("SELECT owner_key,job_id,subscription_id FROM mw_job_events WHERE event_id=?", (source_event_id,))
        if not source or tuple(source) != (owner_key, job_id, subscription_id):
            raise MediaWorkflowError("NOT_FOUND", "未找到当前媒体库的投递来源事件")
        existing = await tx.fetchone("SELECT event_id FROM mw_outbox WHERE source_event_id=? AND kind=?", (source_event_id, kind))
        if existing:
            return existing[0]
        event_id = uuid4().hex
        event = DeliveryEvent(event_id, source_event_id, kind, owner_key, job_id, subscription_id, payload)
        plan = await self.prepare_in(tx, event) if self.prepare_in else self.prepare(event) if self.prepare else None
        frozen = {**payload, "plan": asdict(plan) if plan else None}
        parts = [{"part_id": p.part_id, "channel": p.channel, "state": "pending", "retryable": False} for p in plan.parts] if plan else []
        now = self.clock()
        await tx.execute(
            """INSERT INTO mw_outbox(event_id,source_event_id,job_id,subscription_id,owner_key,kind,dedupe_key,payload_json,
            state,receipt_json,available_at_ms,created_at_ms,updated_at_ms) VALUES(?,?,?,?,?,?,?,?,'pending',?,?,?,?)""",
            (
                event_id,
                source_event_id,
                job_id,
                subscription_id,
                owner_key,
                kind,
                f"{source_event_id}/{kind}",
                _dump(frozen),
                _dump({"parts": parts}),
                now,
                now,
                now,
            ),
        )
        return event_id

    async def _updated(self, tx, row, state, parts, now, *, code=None):
        available = _next_pending(parts, now)[1] if state == "pending" else now
        changed = await tx.execute(
            """UPDATE mw_outbox SET state=?,receipt_json=?,error_code=?,revision=revision+1,
            lease_owner=NULL,lease_until_ms=NULL,updated_at_ms=?,available_at_ms=? WHERE event_id=? AND revision=?""",
            (state, _dump({"parts": parts}), code, now, available, row["event_id"], row["revision"]),
        )
        if changed != 1:
            raise MediaWorkflowError("REVISION_CONFLICT", "投递回执已变化")
        source = await tx.fetchone("SELECT * FROM mw_job_events WHERE event_id=?", (row["source_event_id"],))
        ctx = CommandContext(
            actor_key=source["actor_key"],
            origin=source["origin"],
            trace_id=source["trace_id"],
            request_id=source["request_id"],
            backend_instance_id=source["backend_instance_id"],
        )
        await self.events.append_in(
            tx,
            "delivery.updated",
            context=ctx,
            owner_key=row["owner_key"],
            job_id=row["job_id"],
            subscription_id=row["subscription_id"],
            code=code,
            level="WARNING" if code else "INFO",
            payload={"state": state, "counts": dict(Counter(p["state"] for p in parts))},
            now_ms=now,
        )

    async def claim(self, now: int, worker: str, *, lease_ms: int) -> DispatchClaim | None:
        async with self.db.transaction() as tx:
            expired = await tx.fetchall("SELECT * FROM mw_outbox WHERE state='dispatching' AND lease_until_ms<=? ORDER BY lease_until_ms LIMIT 32", (now,))
            for row in expired:
                parts = json.loads(row["receipt_json"] or "{}").get("parts", [])
                for part in parts:
                    if part["state"] == "dispatching":
                        part.update(state="unknown", code="DELIVERY_OUTCOME_UNKNOWN", retryable=False)
                await self._updated(tx, row, "unknown", parts, now, code="DELIVERY_OUTCOME_UNKNOWN")
            while True:
                row = await tx.fetchone(
                    f"SELECT * FROM {_OUTBOX_ROWS} WHERE state='pending' AND available_at_ms<=? ORDER BY available_at_ms,created_at_ms,event_id LIMIT 1", (now,)
                )
                if row is None:
                    return None
                parts = _receipt_parts(row)
                if row["effective_state"] == "unknown":
                    await self._updated(tx, row, "unknown", parts, now, code=parts[0]["code"])
                    continue
                pending, available = _next_pending(parts, now)
                if available <= now:
                    break
                # Older pending rows may still be indexed as due despite the persisted receipt deadline.
                await tx.execute("UPDATE mw_outbox SET available_at_ms=? WHERE event_id=?", (available, row["event_id"]))
            plan = json.loads(row["payload_json"]).get("plan")
            if not plan or not pending:
                await self._updated(tx, row, "failed", parts, now, code="DELIVERY_PLAN_MISSING")
                return None
            selected = next((p for p in plan["parts"] if p["part_id"] == pending["part_id"]), None)
            if selected is None:
                await self._updated(tx, row, "failed", parts, now, code="DELIVERY_PLAN_MISSING")
                return None
            pending["state"] = "dispatching"
            epoch = row["dispatch_epoch"] + 1
            changed = await tx.execute(
                """UPDATE mw_outbox SET state='dispatching',revision=revision+1,dispatch_epoch=?,
                lease_owner=?,lease_until_ms=?,attempt_count=attempt_count+1,receipt_json=?,updated_at_ms=?
                WHERE event_id=? AND revision=? AND state='pending'""",
                (epoch, worker, now + lease_ms, _dump({"parts": parts}), now, row["event_id"], row["revision"]),
            )
            return DispatchClaim(row["event_id"], epoch, worker, DeliveryPart(**selected)) if changed else None

    async def record(self, claim: DispatchClaim, receipt: ChannelReceipt, now: int) -> None:
        if receipt.part_id != claim.part.part_id:
            raise ValueError("Receipt belongs to a different notification part")
        async with self.db.transaction() as tx:
            row = await tx.fetchone(
                """SELECT * FROM mw_outbox WHERE event_id=? AND state='dispatching' AND dispatch_epoch=?
                                        AND lease_owner=? AND lease_until_ms>?""",
                (claim.event_id, claim.epoch, claim.worker, now),
            )
            if not row:
                raise MediaWorkflowError("LEASE_LOST", "投递租约已失效")
            parts = json.loads(row["receipt_json"])["parts"]
            part = next(p for p in parts if p["part_id"] == receipt.part_id)
            if part["state"] != "dispatching":
                raise MediaWorkflowError("LEASE_LOST", "分段投递租约已失效")
            part.update(asdict(receipt))
            wait_ms = int(1000 * max(0, receipt.retry_after or 0))
            if self._resends_automatically(row, part):
                retries = part.get("auto_retries", 0)
                wait_ms = max(wait_ms, _auto_retry_wait_ms(retries))
                part.update(state="pending", retryable=False, retry_from_code=receipt.code, auto_retries=retries + 1)
            part["retry_at_ms"] = now + wait_ms
            await self._updated(tx, row, _state(parts), parts, now, code=_explaining_code(parts))

    @staticmethod
    def _resends_automatically(row, part: dict) -> bool:
        if not notification_retry_allowed(part["state"], part) or part.get("auto_retries", 0) >= AUTO_RETRY_LIMIT:
            return False
        return json.loads(row["payload_json"]).get("kind") != _TEST_PUSH

    @staticmethod
    def _view(row):
        parts = _receipt_parts(row)
        view = _delivery_summary(row, parts)
        view.update({k: row[k] for k in ("source_event_id", "job_id", "subscription_id", "kind", "attempt_count")})
        view["channels"] = list(dict.fromkeys(p["channel"] for p in parts))
        view["parts"] = [{k: p.get(k) for k in ("part_id", "channel", "state", "message_id", "code", "retryable")} for p in parts]
        code = row["error_code"] if view["state"] == row["state"] else parts[0]["code"]
        view["error"] = {"code": code} if code else None
        view["created_at"] = timestamp(row["created_at_ms"])
        return view

    async def get(self, event_id: str, owner_key: str, *, tx: SqlTransaction | None = None) -> dict:
        row = await (tx or self.db).fetchone(f"SELECT * FROM {_OUTBOX_ROWS} WHERE event_id=? AND owner_key=?", (event_id, owner_key))
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "投递回执不存在")
        return self._view(row)

    async def list(
        self,
        owner_key: str,
        *,
        cursor: str | None = None,
        limit: int = 50,
        job_id: str | None = None,
        subscription_id: str | None = None,
        kind: str | None = None,
        state: str | None = None,
    ) -> dict:
        rows = await self.db.fetchall(
            f"""SELECT * FROM {_OUTBOX_ROWS} WHERE owner_key=? AND event_id>? AND (? IS NULL OR job_id=?)
            AND (? IS NULL OR subscription_id=?) AND (? IS NULL OR kind=?) AND (? IS NULL OR effective_state=?) ORDER BY event_id LIMIT ?""",
            (owner_key, cursor or "", job_id, job_id, subscription_id, subscription_id, kind, kind, state, state, limit + 1),
        )
        return {"items": [self._view(r) for r in rows[:limit]], "next_cursor": rows[limit - 1]["event_id"] if len(rows) > limit else None}

    async def _requeue_in(self, tx: SqlTransaction, event_id: str, owner_key: str, expected_revision: int, action: str, selects) -> dict:
        row = await tx.fetchone(f"SELECT * FROM {_OUTBOX_ROWS} WHERE event_id=? AND owner_key=?", (event_id, owner_key))
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "投递回执不存在")
        if row["revision"] != expected_revision:
            raise MediaWorkflowError("REVISION_CONFLICT", "投递回执版本已变化", details={"current_revision": row["revision"]})
        view = self._view(row)
        if not view["actions"][action]:
            if action == "retry":
                code = "DELIVERY_OUTCOME_UNKNOWN" if view["state"] == "unknown" else "ACTION_NOT_SUPPORTED"
                raise MediaWorkflowError(code, "该投递没有可安全重试的未发送分段")
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "该投递没有结果不确定的分段")
        parts = _receipt_parts(row)
        for part in parts:
            if selects(part):
                # Each requeue by hand starts a new round of automatic resends.
                part.update(state="pending", code=None, retryable=False, retry_from_code=part.get("code"), auto_retries=0)
        await self._updated(tx, row, "pending", parts, self.clock())
        return await self.get(event_id, owner_key, tx=tx)

    async def retry_in(self, tx: SqlTransaction, event_id: str, owner_key: str, expected_revision: int) -> dict:
        """Requeue the parts that were refused before they were sent."""
        return await self._requeue_in(tx, event_id, owner_key, expected_revision, "retry", lambda part: notification_retry_allowed(part["state"], part))

    async def resend_in(self, tx: SqlTransaction, event_id: str, owner_key: str, expected_revision: int) -> dict:
        """Requeue parts whose outcome is unknown, with any refused before sending; a part that did arrive shows twice."""
        return await self._requeue_in(
            tx, event_id, owner_key, expected_revision, "resend", lambda part: part["state"] == "unknown" or notification_retry_allowed(part["state"], part)
        )
