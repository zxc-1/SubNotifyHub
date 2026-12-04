from __future__ import annotations

import asyncio
import contextlib
import json
import logging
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
            raise RetryableNotifyError("simulated transient error", not_delivered=True)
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
        raise RetryableNotifyError("simulated permanent delivery failure", not_delivered=True)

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


@contextlib.contextmanager
def _capture_worker_logs():
    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Capture(level=logging.DEBUG)
    base = logging.getLogger("notifier.worker")
    old_level, old_propagate = base.level, base.propagate
    base.addHandler(handler)
    base.setLevel(logging.DEBUG)
    base.propagate = False
    try:
        yield records
    finally:
        base.removeHandler(handler)
        base.setLevel(old_level)
        base.propagate = old_propagate


def _use_fast_retry_settings(monkeypatch, tmp_path: Path, *, backoff_max: str = "0.02") -> Path:
    dl_dir = tmp_path / "deadletters"
    monkeypatch.setenv("NOTIFIER_WORKER_CONCURRENCY", "1")
    monkeypatch.setenv("NOTIFIER_MAX_QUEUE_SIZE", "10")
    monkeypatch.setenv("NOTIFIER_ENQUEUE_TIMEOUT", "0")
    monkeypatch.setenv("NOTIFIER_MAX_RETRY", "3")
    monkeypatch.setenv("NOTIFIER_RETRY_BACKOFF_BASE", "0.01")
    monkeypatch.setenv("NOTIFIER_RETRY_BACKOFF_MAX_SEC", backoff_max)
    monkeypatch.setenv("NOTIFIER_RETRY_JITTER_RATIO", "0")
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(dl_dir))
    reload_settings()
    return dl_dir


def _deadletter_records(dl_dir: Path) -> list[dict]:
    return [json.loads(line) for p in sorted(dl_dir.glob("*.jsonl")) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


@pytest.mark.asyncio
async def test_notifier_worker_runtime_flow_does_not_resend_when_delivery_is_unknown(monkeypatch, tmp_path: Path, capsys) -> None:
    # 读超时 / Telegram 5xx：消息可能已经在群里了，自动重发会出现两条；写死信，让人核对后再补。
    calls: list[str] = []
    handled_event = asyncio.Event()

    async def handler(payload: dict) -> None:
        calls.append(str(payload["Item"]["Id"]))
        handled_event.set()
        raise RetryableNotifyError("Telegram 网络异常：ReadTimeout: timed out", not_delivered=False)

    dl_dir = _use_fast_retry_settings(monkeypatch, tmp_path)
    worker = NotificationWorker(handler=handler)
    with _capture_worker_logs() as logs:
        await worker.start()
        enqueue_result = await worker.enqueue(_sample_payload("404"))
        assert enqueue_result.ok is True
        await asyncio.wait_for(handled_event.wait(), timeout=1.5)
        # 退避只有 0.01~0.02 秒：留一小段时间，要是还会自动重发，这里就能看到第二次调用
        await asyncio.sleep(0.1)
        await worker.stop()

    assert calls == ["404"]
    records = _deadletter_records(dl_dir)
    assert [r["reason"] for r in records] == ["delivery_unknown"]
    record = records[0]
    assert record["attempts"] == 1
    assert record["item_id"] == "404"
    assert record["payload"]["Item"] == _sample_payload("404")["Item"]
    assert record["error_type"] == "RetryableNotifyError"
    assert record["error_code"] == "worker.notify.delivery_failed"
    warnings = [r.getMessage() for r in logs if r.levelno >= logging.WARNING]
    # 指到配置页「没发出去的通知」：那里补发不查入队去重，不用再拼 replay_deadletter --apply 命令
    hints = [m for m in warnings if "没发出去的通知" in m]
    assert len(hints) == 1, warnings
    assert "核对" in hints[0]
    assert "--apply" not in hints[0]

    # 死信里是原始 Emby payload，现有重放工具按 reason 就能选中（这里只预览，不加 --apply）
    from tools import replay_deadletter

    capsys.readouterr()
    assert replay_deadletter.main(["--reason", "delivery_unknown", "--file", str(sorted(dl_dir.glob("*.jsonl"))[0])]) == 0
    out = capsys.readouterr().out
    assert "reason=delivery_unknown" in out
    assert "preview matched=1 apply=false" in out


@pytest.mark.asyncio
async def test_notifier_worker_runtime_flow_warns_for_every_notification_whose_delivery_is_unknown(monkeypatch, tmp_path: Path) -> None:
    # Telegram 抖一下往往连着几条都说不准：每条都要单独提醒，不能被同类告警节流吞掉，否则只会去核对第一条
    calls: list[str] = []
    both_handled = asyncio.Event()

    async def handler(payload: dict) -> None:
        calls.append(str(payload["Item"]["Id"]))
        if len(calls) == 2:
            both_handled.set()
        raise RetryableNotifyError("Telegram transient failure status=502: Bad Gateway", not_delivered=False)

    dl_dir = _use_fast_retry_settings(monkeypatch, tmp_path)
    worker = NotificationWorker(handler=handler)
    with _capture_worker_logs() as logs:
        await worker.start()
        assert (await worker.enqueue(_sample_payload("406"))).ok is True
        assert (await worker.enqueue(_sample_payload("407"))).ok is True
        await asyncio.wait_for(both_handled.wait(), timeout=1.5)
        await asyncio.sleep(0.1)
        await worker.stop()

    assert calls == ["406", "407"]
    assert sorted(r["item_id"] for r in _deadletter_records(dl_dir)) == ["406", "407"]
    warnings = [r.getMessage() for r in logs if r.levelno >= logging.WARNING]
    hints = [m for m in warnings if "没发出去的通知" in m]
    assert len(hints) == 2, warnings


@pytest.mark.asyncio
async def test_notifier_worker_runtime_flow_delivery_unknown_direct_content_does_not_suggest_replay(monkeypatch, tmp_path: Path) -> None:
    # MediaHelp 直接推送的是渲染好的通知内容，死信里不是 Emby 回调：重放工具补不了，不能叫人去 --apply
    from domain.models import NotificationContent

    calls: list[str] = []
    handled_event = asyncio.Event()

    async def handler(payload: NotificationContent) -> None:
        calls.append(payload.text or "")
        handled_event.set()
        raise RetryableNotifyError("Telegram transient failure status=502: Bad Gateway", not_delivered=False)

    dl_dir = _use_fast_retry_settings(monkeypatch, tmp_path)
    worker = NotificationWorker(handler=handler)
    with _capture_worker_logs() as logs:
        await worker.start()
        assert (await worker.enqueue(NotificationContent(text="MediaHelp 订阅更新"))).ok is True
        await asyncio.wait_for(handled_event.wait(), timeout=1.5)
        await asyncio.sleep(0.1)
        await worker.stop()

    assert calls == ["MediaHelp 订阅更新"]
    assert [r["reason"] for r in _deadletter_records(dl_dir)] == ["delivery_unknown"]
    warnings = [r.getMessage() for r in logs if r.levelno >= logging.WARNING]
    hints = [m for m in warnings if "没有自动重发" in m]
    assert len(hints) == 1, warnings
    # 指到配置页「没发出去的通知」：那里能按通知内容补发
    assert "没发出去的通知" in hints[0]
    assert "--apply" not in hints[0]


@pytest.mark.asyncio
async def test_notifier_worker_runtime_flow_waits_retry_after_before_resending_rate_limited_notification(monkeypatch, tmp_path: Path) -> None:
    calls: list[str] = []
    handled_event = asyncio.Event()

    async def handler(payload: dict) -> None:
        calls.append(str(payload["Item"]["Id"]))
        if len(calls) == 1:
            raise RetryableNotifyError("Telegram transient failure status=429", retry_after=0.05, not_delivered=True)
        handled_event.set()

    dl_dir = _use_fast_retry_settings(monkeypatch, tmp_path, backoff_max="1")
    worker = NotificationWorker(handler=handler)
    with _capture_worker_logs() as logs:
        await worker.start()
        assert (await worker.enqueue(_sample_payload("429"))).ok is True
        await asyncio.wait_for(handled_event.wait(), timeout=2.0)
        await worker.stop()

    assert calls == ["429", "429"]
    assert any("将在 0.05 秒后重入队" in r.getMessage() for r in logs)
    assert _deadletter_records(dl_dir) == []


@pytest.mark.asyncio
async def test_notifier_worker_runtime_flow_still_retries_failures_before_anything_was_sent(monkeypatch, tmp_path: Path) -> None:
    # 生成通知内容时（还没开始发）就超时，重试不会重复发消息
    from ports.http_client import HttpTimeoutError

    calls: list[str] = []
    handled_event = asyncio.Event()

    async def handler(payload: dict) -> None:
        calls.append(str(payload["Item"]["Id"]))
        if len(calls) == 1:
            raise HttpTimeoutError("TMDB timed out")
        handled_event.set()

    dl_dir = _use_fast_retry_settings(monkeypatch, tmp_path)
    worker = NotificationWorker(handler=handler)
    await worker.start()
    assert (await worker.enqueue(_sample_payload("505"))).ok is True
    await asyncio.wait_for(handled_event.wait(), timeout=2.0)
    await worker.stop()

    assert calls == ["505", "505"]
    assert _deadletter_records(dl_dir) == []
