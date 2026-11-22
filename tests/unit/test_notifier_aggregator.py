from __future__ import annotations

import contextlib
import logging
from types import SimpleNamespace

import pytest

from domain.models import NotificationContent
from notifier.notifiers import aggregator
from notifier.notifiers.aggregator import AggregatingNotifier


@pytest.mark.asyncio
async def test_aggregating_notifier_sends_directly_when_flush_task_creation_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[NotificationContent] = []

    class _Base:
        async def send(self, content: NotificationContent) -> None:
            sent.append(content)

    def _fail_create_task(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("task creation rejected")

    monkeypatch.setattr(
        aggregator,
        "get_settings",
        lambda: SimpleNamespace(
            NOTIFIER_AGGREGATE_WINDOW=30.0,
            NOTIFIER_AGGREGATE_MAX_ITEMS=20,
        ),
    )
    monkeypatch.setattr(aggregator, "create_task_logged", _fail_create_task)

    notifier = AggregatingNotifier(_Base())
    content = NotificationContent(
        text="demo",
        media_type="Episode",
        series_name="Demo Series",
        series_id="series-1",
    )

    await notifier.send(content)

    assert sent == [content]
    assert notifier._groups == {}


# ---- 聚合 flush 失败：以前只打日志，整组通知直接丢失 ----


def _agg_settings(tmp_path, *, window: float = 0.01, max_items: int = 20, max_retry: int = 3) -> SimpleNamespace:
    return SimpleNamespace(
        NOTIFIER_AGGREGATE_WINDOW=window,
        NOTIFIER_AGGREGATE_MAX_ITEMS=max_items,
        NOTIFIER_MAX_RETRY=max_retry,
        # 退避为 0：只验证重试次数和死信，不真的等。
        NOTIFIER_RETRY_BACKOFF_BASE=0.0,
        NOTIFIER_RETRY_BACKOFF_MAX_SEC=0.0,
        NOTIFIER_RETRY_JITTER_RATIO=0.0,
        NOTIFIER_DEADLETTER_DIR=str(tmp_path / "deadletter"),
    )


def _use_settings(monkeypatch: pytest.MonkeyPatch, settings: SimpleNamespace) -> None:
    from notifier import worker_deadletter
    from settings import runtime

    # 窗口在聚合器里读，重试策略在 AggregationDelivery 里经 settings.runtime 读，死信目录在 worker_deadletter 里读
    monkeypatch.setattr(aggregator, "get_settings", lambda: settings)
    monkeypatch.setattr(runtime, "get_settings", lambda: settings)
    monkeypatch.setattr(worker_deadletter, "get_settings", lambda: settings)


def _episode(n: int) -> NotificationContent:
    return NotificationContent(
        text=f"ep{n}",
        media_type="Episode",
        series_name="Demo Series",
        series_id="series-1",
        season_number=1,
        episode_number=n,
    )


def _deadletters(tmp_path) -> list[dict]:
    import json

    out: list[dict] = []
    for p in sorted((tmp_path / "deadletter").glob("notify_deadletter_*.jsonl")):
        out.extend(json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip())
    return out


async def _drain(notifier: AggregatingNotifier) -> None:
    import asyncio

    while notifier._local_tasks:
        await asyncio.gather(*list(notifier._local_tasks), return_exceptions=True)
        await asyncio.sleep(0)


@contextlib.contextmanager
def _capture_aggregator_logs():
    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Capture(level=logging.DEBUG)
    # 死信那条 ❌ 日志由 AggregationDelivery 打
    base = logging.getLogger("notifier.aggregation_delivery")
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


class _FlakyBase:
    def __init__(self, failures: list[BaseException]) -> None:
        self.failures = list(failures)
        self.calls: list[NotificationContent] = []

    async def send(self, content: NotificationContent) -> None:
        self.calls.append(content)
        if self.failures:
            raise self.failures.pop(0)


@pytest.mark.asyncio
async def test_window_flush_retries_transient_failure_then_delivers(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from notifier.errors import RetryableNotifyError

    _use_settings(monkeypatch, _agg_settings(tmp_path))
    # 429、建连失败这类确定没送达的失败才重试
    base = _FlakyBase([RetryableNotifyError("429", not_delivered=True), RetryableNotifyError("connect refused", not_delivered=True)])
    notifier = AggregatingNotifier(base)

    await notifier.send(_episode(1))
    await _drain(notifier)

    assert len(base.calls) == 3
    assert _deadletters(tmp_path) == []


@pytest.mark.asyncio
async def test_window_flush_writes_deadletter_after_retries_exhausted(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from notifier.errors import RetryableNotifyError

    _use_settings(monkeypatch, _agg_settings(tmp_path, max_retry=1))
    base = _FlakyBase([RetryableNotifyError("down", not_delivered=True) for _ in range(5)])
    notifier = AggregatingNotifier(base)

    await notifier.send(_episode(1))
    await _drain(notifier)

    # 首发 + 1 次重试
    assert len(base.calls) == 2
    records = _deadletters(tmp_path)
    assert [r["reason"] for r in records] == ["aggregate_max_retries_exceeded"]
    assert records[0]["attempts"] == 2
    assert records[0]["payload"]["content"]["text"] == "ep1"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        pytest.param("server_error", id="telegram-5xx"),
        pytest.param("read_timeout", id="read-timeout"),
        pytest.param("channel_timeout", id="composite-wait-for-timeout"),
    ],
)
async def test_window_flush_does_not_resend_when_it_may_have_been_delivered(monkeypatch: pytest.MonkeyPatch, tmp_path, failure: str) -> None:
    # 5xx、读超时、渠道超时都可能是消息其实已经发出去了：重发会在群里出现两条。
    from notifier.errors import RetryableNotifyError

    errors = {
        "server_error": RetryableNotifyError("Telegram transient failure status=502"),
        "read_timeout": RetryableNotifyError("Telegram 网络异常：ReadTimeout"),
        "channel_timeout": TimeoutError(),
    }
    _use_settings(monkeypatch, _agg_settings(tmp_path))
    base = _FlakyBase([errors[failure]])
    notifier = AggregatingNotifier(base)

    with _capture_aggregator_logs() as records:
        await notifier.send(_episode(1))
        await _drain(notifier)

    assert len(base.calls) == 1
    deadletters = _deadletters(tmp_path)
    assert [r["reason"] for r in deadletters] == ["aggregate_delivery_unknown"]
    assert deadletters[0]["kind"] == "aggregate_notification"
    errors_logged = [r.getMessage() for r in records if r.levelname == "ERROR"]
    assert any("可能" in m and "核对" in m and "replay_deadletter" in m for m in errors_logged), errors_logged


@pytest.mark.asyncio
async def test_window_flush_deadletter_tells_how_to_replay(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from notifier.errors import PermanentNotifyError

    _use_settings(monkeypatch, _agg_settings(tmp_path))
    notifier = AggregatingNotifier(_FlakyBase([PermanentNotifyError("chat not found")]))

    with _capture_aggregator_logs() as records:
        await notifier.send(_episode(1))
        await _drain(notifier)

    assert any("replay_deadletter --aggregated" in r.getMessage() for r in records if r.levelname == "ERROR")


@pytest.mark.asyncio
async def test_window_flush_does_not_retry_permanent_failure(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from notifier.errors import PermanentNotifyError

    _use_settings(monkeypatch, _agg_settings(tmp_path))
    base = _FlakyBase([PermanentNotifyError("chat not found")])
    notifier = AggregatingNotifier(base)

    await notifier.send(_episode(1))
    await _drain(notifier)

    assert len(base.calls) == 1
    assert [r["reason"] for r in _deadletters(tmp_path)] == ["aggregate_non_retryable"]


@pytest.mark.asyncio
async def test_full_group_failure_keeps_whole_group(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    # 攒满立即发送失败时，以前只有触发的那一集会被 worker 重试，前面攒的几集直接丢失。
    from notifier.errors import PermanentNotifyError

    _use_settings(monkeypatch, _agg_settings(tmp_path, max_items=2))
    base = _FlakyBase([PermanentNotifyError("chat not found")])
    notifier = AggregatingNotifier(base)

    await notifier.send(_episode(1))
    await notifier.send(_episode(2))
    await _drain(notifier)

    assert len(base.calls) == 1
    assert "共 2 集" in base.calls[0].text
    records = _deadletters(tmp_path)
    assert [r["reason"] for r in records] == ["aggregate_non_retryable"]
    assert "共 2 集" in records[0]["payload"]["content"]["text"]
    assert notifier._groups == {}


@pytest.mark.asyncio
async def test_close_sends_buffered_groups_before_shutdown(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    # 退出时 TaskRegistry 会取消还在等窗口的 flush 任务；先把攒着的发出去。
    _use_settings(monkeypatch, _agg_settings(tmp_path, window=30.0))
    base = _FlakyBase([])
    notifier = AggregatingNotifier(base)

    await notifier.send(_episode(1))
    await notifier.send(_episode(2))
    assert base.calls == []

    await notifier.aclose()

    assert len(base.calls) == 1
    assert "共 2 集" in base.calls[0].text
    assert notifier._groups == {}
    # 关闭之后新来的通知不再攒批，直接发。
    await notifier.send(_episode(3))
    assert [c.text for c in base.calls[1:]] == ["ep3"]
    # 被提前发掉的组不会在原来的窗口到点时再发一次：关闭时它的任务已经收掉了。
    assert not notifier._local_tasks
    assert _deadletters(tmp_path) == []


@pytest.mark.asyncio
async def test_cancelled_window_flush_writes_deadletter(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    import asyncio

    _use_settings(monkeypatch, _agg_settings(tmp_path, window=30.0))
    base = _FlakyBase([])
    notifier = AggregatingNotifier(base)

    await notifier.send(_episode(1))
    tasks = list(notifier._local_tasks)
    assert len(tasks) == 1
    # 让任务先跑到等窗口那一步（真实退出时取消的都是已经在等窗口的任务）。
    await asyncio.sleep(0)
    tasks[0].cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

    assert base.calls == []
    records = _deadletters(tmp_path)
    assert [r["reason"] for r in records] == ["aggregate_cancelled"]
    assert records[0]["payload"]["content"]["text"] == "ep1"


@pytest.mark.asyncio
async def test_close_cancelled_midway_still_saves_every_unsent_group(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    # 退出前排空被超时取消：正在发的组和没发完的组都要记死信，一组都不能丢。
    import asyncio

    _use_settings(monkeypatch, _agg_settings(tmp_path, window=30.0))
    started = asyncio.Event()

    class _HangingBase:
        async def send(self, content: NotificationContent) -> None:
            started.set()
            await asyncio.sleep(30)

    notifier = AggregatingNotifier(_HangingBase())
    await notifier.send(_episode(1))
    await notifier.send(NotificationContent(text="other", media_type="Episode", series_name="Other", series_id="series-2", season_number=1, episode_number=1))
    await asyncio.sleep(0)

    close = asyncio.create_task(notifier.aclose())
    await started.wait()
    close.cancel()
    await asyncio.gather(close, return_exceptions=True)
    await _drain(notifier)

    assert sorted(r["reason"] for r in _deadletters(tmp_path)) == ["aggregate_cancelled", "aggregate_cancelled"]
    assert notifier._groups == {}
    assert not notifier._pending
