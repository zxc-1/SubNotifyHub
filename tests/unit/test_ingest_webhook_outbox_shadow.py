from __future__ import annotations

import asyncio
from collections import deque
from types import SimpleNamespace
from typing import Any

from application.usecases.ingest_emby_webhook import ingest_emby_webhook
from ports.worker import EnqueueResult


class _FakeWorker:
    def __init__(self, result: EnqueueResult) -> None:
        self._result = result
        self.calls = 0

    async def enqueue(self, _payload: Any) -> EnqueueResult:
        self.calls += 1
        return self._result


class _FakeDeduper:
    def __init__(self, *, duplicate: bool = False) -> None:
        self._duplicate = duplicate
        self.mark_calls = 0

    def is_duplicate(self, _key: str) -> bool:
        return self._duplicate

    def mark(self, _key: str) -> None:
        self.mark_calls += 1


class _FailingCheckDeduper(_FakeDeduper):
    def is_duplicate(self, _key: str) -> bool:
        raise RuntimeError("dedup backend unavailable")


class _FailingMarkDeduper(_FakeDeduper):
    def mark(self, _key: str) -> None:
        raise OSError("dedup mark store unavailable")


class _SpyShadowOutbox:
    def __init__(self, *, fail: bool = False) -> None:
        self.rows: list[dict[str, Any]] = []
        self.fail = fail

    async def record_ingest_async(self, **kwargs: Any) -> bool:
        if self.fail:
            raise RuntimeError("shadow write failed")
        self.rows.append(dict(kwargs))
        return True


def _payload(item_id: str) -> dict[str, Any]:
    return {
        "Event": "library.new",
        "LibraryName": "Movies",
        "Item": {"Id": item_id, "Type": "Movie", "Name": f"Item-{item_id}"},
    }


def _flat_payload(item_id: str) -> dict[str, Any]:
    return {
        "NotificationType": "ItemAdded",
        "LibraryName": "Docs",
        "ItemId": item_id,
        "ItemName": f"Flat-{item_id}",
    }


def test_ingest_writes_shadow_row_when_accepted() -> None:
    worker = _FakeWorker(EnqueueResult.ok_result())
    deduper = _FakeDeduper(duplicate=False)
    outbox = _SpyShadowOutbox()
    ctx = SimpleNamespace(
        recent_webhook_times=deque(maxlen=2000),
        webhook_outbox_shadow=outbox,
    )

    result = asyncio.run(
        ingest_emby_webhook(
            _payload("100"),
            ctx=ctx,
            worker=worker,
            deduper=deduper,
        )
    )

    assert result.status == "ACCEPTED"
    assert worker.calls == 1
    assert deduper.mark_calls == 1
    assert len(outbox.rows) == 1
    row = outbox.rows[0]
    assert row["ingest_status"] == "ACCEPTED"
    assert row["enqueue_ok"] is True
    assert row["item_id"] == "100"


def test_ingest_writes_shadow_row_when_duplicate_before_enqueue() -> None:
    worker = _FakeWorker(EnqueueResult.ok_result())
    deduper = _FakeDeduper(duplicate=True)
    outbox = _SpyShadowOutbox()
    ctx = SimpleNamespace(
        recent_webhook_times=deque(maxlen=2000),
        webhook_outbox_shadow=outbox,
    )

    result = asyncio.run(
        ingest_emby_webhook(
            _payload("200"),
            ctx=ctx,
            worker=worker,
            deduper=deduper,
        )
    )

    assert result.status == "DUPLICATE"
    assert worker.calls == 0
    assert deduper.mark_calls == 0
    assert len(outbox.rows) == 1
    row = outbox.rows[0]
    assert row["ingest_status"] == "DUPLICATE"
    assert row["enqueue_ok"] is False
    assert row["reason"] == "dedup_hit_before_enqueue"


def test_ingest_extracts_flat_item_fields_for_result_and_shadow_outbox() -> None:
    worker = _FakeWorker(EnqueueResult.ok_result())
    outbox = _SpyShadowOutbox()
    ctx = SimpleNamespace(
        recent_webhook_times=deque(maxlen=2000),
        webhook_outbox_shadow=outbox,
    )

    result = asyncio.run(
        ingest_emby_webhook(
            _flat_payload("310"),
            ctx=ctx,
            worker=worker,
            deduper=None,
        )
    )

    assert result.status == "ACCEPTED"
    assert result.item_id == "310"
    assert result.item_name == "Flat-310"
    assert len(outbox.rows) == 1
    assert outbox.rows[0]["item_id"] == "310"
    assert outbox.rows[0]["item_name"] == "Flat-310"


def test_ingest_fail_opens_when_dedup_check_backend_fails() -> None:
    worker = _FakeWorker(EnqueueResult.ok_result())
    deduper = _FailingCheckDeduper()
    outbox = _SpyShadowOutbox()
    ctx = SimpleNamespace(
        recent_webhook_times=deque(maxlen=2000),
        webhook_outbox_shadow=outbox,
    )

    result = asyncio.run(
        ingest_emby_webhook(
            _payload("250"),
            ctx=ctx,
            worker=worker,
            deduper=deduper,
        )
    )

    assert result.status == "ACCEPTED"
    assert worker.calls == 1
    assert deduper.mark_calls == 1
    assert len(outbox.rows) == 1
    assert outbox.rows[0]["ingest_status"] == "ACCEPTED"


def test_ingest_fail_opens_when_dedup_mark_backend_fails_after_enqueue() -> None:
    worker = _FakeWorker(EnqueueResult.ok_result())
    deduper = _FailingMarkDeduper(duplicate=False)
    outbox = _SpyShadowOutbox()
    ctx = SimpleNamespace(
        recent_webhook_times=deque(maxlen=2000),
        webhook_outbox_shadow=outbox,
    )

    result = asyncio.run(
        ingest_emby_webhook(
            _payload("260"),
            ctx=ctx,
            worker=worker,
            deduper=deduper,
        )
    )

    assert result.status == "ACCEPTED"
    assert worker.calls == 1
    assert len(outbox.rows) == 1
    assert outbox.rows[0]["ingest_status"] == "ACCEPTED"


def test_ingest_shadow_write_failure_does_not_break_main_flow() -> None:
    worker = _FakeWorker(EnqueueResult.ok_result())
    deduper = _FakeDeduper(duplicate=False)
    outbox = _SpyShadowOutbox(fail=True)
    ctx = SimpleNamespace(
        recent_webhook_times=deque(maxlen=2000),
        webhook_outbox_shadow=outbox,
    )

    result = asyncio.run(
        ingest_emby_webhook(
            _payload("300"),
            ctx=ctx,
            worker=worker,
            deduper=deduper,
        )
    )

    assert result.status == "ACCEPTED"
    assert worker.calls == 1
    assert deduper.mark_calls == 1
