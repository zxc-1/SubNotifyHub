from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from notifier.errors import RetryableNotifyError
from notifier.worker import NotificationWorker
from ports.worker import EnqueueStatus
from settings.runtime import reload_settings


def _sample_payload(item_id: str = "1") -> dict:
    return {
        "Event": "library.new",
        "Item": {
            "Id": item_id,
            "Type": "Movie",
            "Name": "Integration Demo",
        },
    }


@pytest.mark.asyncio
async def test_notifier_worker_runtime_flow_processes_enqueued_payload(monkeypatch, tmp_path: Path) -> None:
    handled: list[dict] = []
    handled_event = asyncio.Event()

    async def handler(payload: dict) -> None:
        handled.append(payload)
        handled_event.set()

    monkeypatch.setenv("NOTIFIER_WORKER_CONCURRENCY", "1")
    monkeypatch.setenv("NOTIFIER_MAX_QUEUE_SIZE", "10")
    monkeypatch.setenv("NOTIFIER_ENQUEUE_TIMEOUT", "0")
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(tmp_path / "deadletters"))
    reload_settings()

    worker = NotificationWorker(handler=handler)
    await worker.start()

    enqueue_result = await worker.enqueue(_sample_payload("101"))
    assert enqueue_result.ok is True
    assert enqueue_result.status == EnqueueStatus.OK

    await asyncio.wait_for(handled_event.wait(), timeout=1.5)
    await worker.stop()

    assert len(handled) == 1
    assert handled[0]["Event"] == "library.new"
    assert handled[0]["Item"] == _sample_payload("101")["Item"]
    assert handled[0]["_trace_id"] == ""
    assert handled[0]["_kind"] == ""
    assert worker.running_workers == 0


@pytest.mark.asyncio
async def test_notifier_worker_runtime_flow_retries_then_succeeds_without_webhook_entry(monkeypatch, tmp_path: Path) -> None:
    attempts: list[str] = []
    handled_event = asyncio.Event()

    async def flaky_handler(payload: dict) -> None:
        attempts.append(str(payload["Item"]["Id"]))
        if len(attempts) == 1:
            raise RetryableNotifyError("simulated transient error")
        handled_event.set()

    monkeypatch.setenv("NOTIFIER_WORKER_CONCURRENCY", "1")
    monkeypatch.setenv("NOTIFIER_MAX_QUEUE_SIZE", "10")
    monkeypatch.setenv("NOTIFIER_ENQUEUE_TIMEOUT", "0")
    monkeypatch.setenv("NOTIFIER_MAX_RETRY", "3")
    monkeypatch.setenv("NOTIFIER_RETRY_BACKOFF_BASE", "0.01")
    monkeypatch.setenv("NOTIFIER_RETRY_BACKOFF_MAX_SEC", "0.02")
    monkeypatch.setenv("NOTIFIER_RETRY_JITTER_RATIO", "0")
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(tmp_path / "deadletters"))
    reload_settings()

    worker = NotificationWorker(handler=flaky_handler)
    await worker.start()

    enqueue_result = await worker.enqueue(_sample_payload("202"))
    assert enqueue_result.ok is True
    assert enqueue_result.status == EnqueueStatus.OK

    await asyncio.wait_for(handled_event.wait(), timeout=2.0)
    await worker.stop()

    assert attempts == ["202", "202"]
    assert not list((tmp_path / "deadletters").glob("*.json"))


@pytest.mark.asyncio
async def test_notifier_worker_runtime_flow_writes_runtime_policy_fields_to_deadletter(monkeypatch, tmp_path: Path) -> None:
    handled_event = asyncio.Event()

    async def broken_handler(payload: dict) -> None:
        del payload
        handled_event.set()
        raise RetryableNotifyError("simulated permanent delivery failure")

    monkeypatch.setenv("NOTIFIER_WORKER_CONCURRENCY", "1")
    monkeypatch.setenv("NOTIFIER_MAX_QUEUE_SIZE", "10")
    monkeypatch.setenv("NOTIFIER_ENQUEUE_TIMEOUT", "0")
    monkeypatch.setenv("NOTIFIER_MAX_RETRY", "0")
    monkeypatch.setenv("NOTIFIER_RETRY_BACKOFF_BASE", "0.01")
    monkeypatch.setenv("NOTIFIER_RETRY_BACKOFF_MAX_SEC", "0.01")
    monkeypatch.setenv("NOTIFIER_RETRY_JITTER_RATIO", "0")
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(tmp_path / "deadletters"))
    reload_settings()

    worker = NotificationWorker(handler=broken_handler)
    await worker.start()

    enqueue_result = await worker.enqueue(_sample_payload("303"))
    assert enqueue_result.ok is True
    assert enqueue_result.status == EnqueueStatus.OK

    await asyncio.wait_for(handled_event.wait(), timeout=1.5)
    await asyncio.sleep(0.2)
    await worker.stop()

    deadletters = list((tmp_path / "deadletters").glob("*.jsonl"))
    assert deadletters
    record = json.loads(deadletters[0].read_text(encoding="utf-8").splitlines()[-1])
    assert record["reason"] == "max_retries_exceeded"
    assert record["error_code"] == "worker.notify.delivery_failed"
    assert record["error_category"] == "integration"
    assert record["error_class"] == "真故障异常"
    assert record["handling_semantics"] == "fail-fast"
    assert record["failure_stage"] == "notifier_worker"
