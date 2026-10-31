"""多渠道发送（CompositeNotifier）：说不准有没有发出去时不能让 worker 整条重发。

- 单个渠道超时：请求可能已经到了下游，按送达不明处理（以前是裸 TimeoutError，worker 当本地 IO 错误重试）
- require_all：已经有渠道发成功、后面的渠道失败时整条重发会让成功的渠道再收一条；并行时也不能取消还在发的渠道

下游渠道用假的（只记调用、按需失败）；CompositeNotifier、worker 重试、死信都走真实代码。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from domain.models import NotificationContent
from notifier.errors import PermanentNotifyError, RetryableNotifyError, is_delivery_unknown, should_retry
from notifier.notifiers.base import Notifier
from notifier.notifiers.composite import CompositeNotifier


class _Channel(Notifier):
    """假下游渠道：记下收到的内容；error 不为空就抛，release 不为空就等它放行。"""

    def __init__(self, name: str, *, error: BaseException | None = None, release: asyncio.Event | None = None) -> None:
        self._notifier_type = name
        self.error = error
        self.release = release
        self.sent: list[str] = []

    async def send(self, content: NotificationContent) -> None:
        if self.release is not None:
            await self.release.wait()
        if self.error is not None:
            raise self.error
        self.sent.append(content.text or "")


def _hangs(name: str) -> _Channel:
    return _Channel(name, release=asyncio.Event())


def _content() -> NotificationContent:
    return NotificationContent(text="📺 三体 S01E01")


def _use_fast_worker_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    from settings.runtime import reload_settings

    dl_dir = tmp_path / "deadletter"
    monkeypatch.setenv("NOTIFIER_WORKER_CONCURRENCY", "1")
    monkeypatch.setenv("NOTIFIER_ENQUEUE_TIMEOUT", "0")
    monkeypatch.setenv("NOTIFIER_MAX_RETRY", "2")
    monkeypatch.setenv("NOTIFIER_RETRY_BACKOFF_BASE", "0.01")
    monkeypatch.setenv("NOTIFIER_RETRY_BACKOFF_MAX_SEC", "0.02")
    monkeypatch.setenv("NOTIFIER_RETRY_JITTER_RATIO", "0")
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(dl_dir))
    reload_settings()
    return dl_dir


def _deadletters(dl_dir: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for p in sorted(dl_dir.glob("*.jsonl")) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


async def _run_through_worker(composite: CompositeNotifier, *, settle: float = 0.15) -> int:
    """真实 worker：handler 调一次 composite.send；返回 handler 被调了几次（重试会多次调用）。"""
    from notifier.worker import NotificationWorker

    calls = 0
    first_call = asyncio.Event()

    async def handler(payload: NotificationContent) -> None:
        nonlocal calls
        calls += 1
        first_call.set()
        await composite.send(payload)

    worker = NotificationWorker(handler=handler)
    await worker.start()
    try:
        assert (await worker.enqueue(_content())).ok is True
        await asyncio.wait_for(first_call.wait(), timeout=2)
        # 退避只有 0.01~0.02 秒：留一段时间，要是还会重试，这里能看到第二次调用
        await asyncio.sleep(settle)
    finally:
        await worker.stop()
    return calls


@pytest.mark.asyncio
async def test_a_channel_that_runs_past_the_time_limit_counts_as_maybe_delivered() -> None:
    # 超时只是不等了：请求可能已经到了下游，重发会多一条
    composite = CompositeNotifier([_hangs("telegram"), _Channel("bark")], require_all=True, timeout_sec=0.05)

    with pytest.raises(RetryableNotifyError) as caught:
        await composite.send(_content())

    assert is_delivery_unknown(caught.value)
    assert should_retry(caught.value), "仍是可重试类错误，只是 worker 会因为送达不明改写死信"
    assert "telegram" in str(caught.value)
    assert "0.05 秒" in str(caught.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("parallel", [False, True], ids=["sequential", "parallel"])
async def test_a_timeout_raised_inside_a_channel_also_counts_as_maybe_delivered(parallel: bool) -> None:
    # 渠道自己抛的超时同样说不准；裸 TimeoutError 是 OSError，worker 会当本地 IO 错误重试
    channels = [_Channel("webhook", error=TimeoutError()), _Channel("bark", error=TimeoutError())]
    composite = CompositeNotifier(channels, parallel=parallel, require_all=False, timeout_sec=5)

    with pytest.raises(RetryableNotifyError) as caught:
        await composite.send(_content())

    assert is_delivery_unknown(caught.value)
    assert "webhook" in str(caught.value)


@pytest.mark.asyncio
async def test_worker_does_not_resend_after_a_channel_timed_out(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    dl_dir = _use_fast_worker_settings(monkeypatch, tmp_path)
    composite = CompositeNotifier([_hangs("telegram"), _Channel("bark")], require_all=True, timeout_sec=0.05)

    calls = await _run_through_worker(composite, settle=0.3)

    assert calls == 1
    records = _deadletters(dl_dir)
    assert [r["reason"] for r in records] == ["delivery_unknown"]
    assert "telegram" in records[0]["error"]


# ---- require_all：已经有渠道发成功，后面的渠道失败 ----

_BARK_FAILURES = {
    "retryable": lambda: RetryableNotifyError("Bark 返回 503", not_delivered=True),
    "rejected": lambda: PermanentNotifyError("Bark 设备 key 无效"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", sorted(_BARK_FAILURES))
@pytest.mark.parametrize("parallel", [False, True], ids=["sequential", "parallel"])
async def test_require_all_counts_a_failure_after_another_channel_succeeded_as_maybe_delivered(parallel: bool, failure: str) -> None:
    # 整条重发会让已经发成功的渠道再收一条：按送达不明抛，worker 不重发、写死信
    telegram = _Channel("telegram")
    composite = CompositeNotifier([telegram, _Channel("bark", error=_BARK_FAILURES[failure]())], parallel=parallel, require_all=True, timeout_sec=5)

    with pytest.raises(RetryableNotifyError) as caught:
        await composite.send(_content())

    assert is_delivery_unknown(caught.value)
    assert should_retry(caught.value), "仍是可重试类错误，只是 worker 会因为送达不明改写死信"
    assert "已发成功：telegram" in str(caught.value)
    assert "bark" in str(caught.value)
    assert telegram.sent == ["📺 三体 S01E01"]


@pytest.mark.asyncio
@pytest.mark.parametrize("parallel", [False, True], ids=["sequential", "parallel"])
async def test_worker_does_not_resend_to_a_channel_that_already_succeeded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, parallel: bool) -> None:
    dl_dir = _use_fast_worker_settings(monkeypatch, tmp_path)
    telegram = _Channel("telegram")
    bark = _Channel("bark", error=RetryableNotifyError("Bark 返回 503", not_delivered=True))
    composite = CompositeNotifier([telegram, bark], parallel=parallel, require_all=True, timeout_sec=5)

    calls = await _run_through_worker(composite)

    assert calls == 1
    assert telegram.sent == ["📺 三体 S01E01"], "telegram 已经收到过，不能再发一次"
    records = _deadletters(dl_dir)
    assert [r["reason"] for r in records] == ["delivery_unknown"]
    assert "已发成功：telegram" in records[0]["error"]


@pytest.mark.asyncio
async def test_parallel_require_all_lets_a_channel_still_sending_finish() -> None:
    # 取消一个发到一半的渠道就说不准它有没有发出去：等它发完（各自有时限）再按结果判断
    telegram = _hangs("telegram")
    bark_failed = asyncio.Event()

    class _FailingBark(_Channel):
        async def send(self, content: NotificationContent) -> None:
            bark_failed.set()
            raise RetryableNotifyError("Bark 返回 503", not_delivered=True)

    async def release_telegram_after_bark_failed() -> None:
        await bark_failed.wait()
        await asyncio.sleep(0.05)
        assert telegram.release is not None
        telegram.release.set()

    composite = CompositeNotifier([telegram, _FailingBark("bark")], parallel=True, require_all=True, timeout_sec=5)
    releaser = asyncio.create_task(release_telegram_after_bark_failed())

    with pytest.raises(RetryableNotifyError) as caught:
        await composite.send(_content())
    await releaser

    assert telegram.sent == ["📺 三体 S01E01"], "bark 失败时 telegram 还在发，不能取消它"
    assert is_delivery_unknown(caught.value)
    assert "已发成功：telegram" in str(caught.value)


@pytest.mark.asyncio
async def test_sequential_require_all_names_the_channels_it_did_not_try() -> None:
    # 顺序模式失败就停：没轮到的渠道也写进消息，人工核对时知道哪些肯定没收到
    webhook = _Channel("webhook")
    channels = [_Channel("telegram"), _Channel("bark", error=PermanentNotifyError("Bark 设备 key 无效")), webhook]
    composite = CompositeNotifier(channels, require_all=True, timeout_sec=5)

    with pytest.raises(RetryableNotifyError, match="没轮到：webhook"):
        await composite.send(_content())
    assert webhook.sent == []


@pytest.mark.asyncio
@pytest.mark.parametrize("parallel", [False, True], ids=["sequential", "parallel"])
async def test_require_any_still_succeeds_when_one_channel_got_it(parallel: bool) -> None:
    # require_all=False：至少一个渠道成功就算发完，行为不变
    telegram = _Channel("telegram")
    bark = _Channel("bark", error=RetryableNotifyError("Bark 返回 503", not_delivered=True))
    composite = CompositeNotifier([bark, telegram], parallel=parallel, require_all=False, timeout_sec=5)

    await composite.send(_content())

    assert telegram.sent == ["📺 三体 S01E01"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("parallel", "require_all"),
    [(False, False), (True, False), (True, True)],
    ids=["sequential_require_any", "parallel_require_any", "parallel_require_all"],
)
async def test_when_every_channel_failed_a_maybe_delivered_failure_decides(parallel: bool, require_all: bool) -> None:
    # 全失败但其中一个可能已经发出去：按送达不明抛，不能让「确定没发」的错误带着整条重发
    channels = [
        _Channel("bark", error=RetryableNotifyError("Bark 返回 503", not_delivered=True)),
        _Channel("telegram", error=RetryableNotifyError("Telegram 读超时", not_delivered=False)),
    ]
    composite = CompositeNotifier(channels, parallel=parallel, require_all=require_all, timeout_sec=5)

    with pytest.raises(RetryableNotifyError) as caught:
        await composite.send(_content())

    assert is_delivery_unknown(caught.value)
    assert "Telegram 读超时" in str(caught.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("parallel", "require_all"),
    [(False, True), (False, False), (True, True)],
    ids=["sequential_require_all", "sequential_require_any", "parallel_require_all"],
)
async def test_a_partly_sent_channel_keeps_the_whole_notification_for_resend(parallel: bool, require_all: bool) -> None:
    # telegram 只发出去前一段、bark 一点没收到：死信要是只留 telegram 剩下的那段，补发后 bark 就缺了前一段。
    # 留整条、按送达不明处理，人工核对后再补
    from core.exceptions.base import ExternalServiceError
    from notifier.errors import mark_unsent_remainder, unsent_remainder

    partly_sent = mark_unsent_remainder(ExternalServiceError("Telegram sendMessage failed: too long（这条通知前面的部分已经发出去了）"), text="第二段")
    channels = [_Channel("telegram", error=partly_sent), _Channel("bark", error=RetryableNotifyError("Bark 返回 503", not_delivered=True))]
    composite = CompositeNotifier(channels, parallel=parallel, require_all=require_all, timeout_sec=5)

    with pytest.raises(RetryableNotifyError) as caught:
        await composite.send(_content())

    assert unsent_remainder(caught.value) is None
    assert is_delivery_unknown(caught.value)
    assert "只发出去一部分：telegram" in str(caught.value)


@pytest.mark.asyncio
async def test_a_channel_cancelled_mid_send_does_not_leave_its_remainder_for_the_whole_notification() -> None:
    # 多渠道时取消原样往外抛，但不能带着 telegram「剩下的部分」：死信只留那一段，bark 就缺了整条
    from notifier.errors import mark_unsent_remainder, unsent_remainder

    class _CancelledMidSend(_Channel):
        async def send(self, content: NotificationContent) -> None:
            raise mark_unsent_remainder(asyncio.CancelledError(), text="第二段")

    composite = CompositeNotifier([_CancelledMidSend("telegram"), _Channel("bark")], require_all=True, timeout_sec=5)

    with pytest.raises(asyncio.CancelledError) as caught:
        await composite.send(_content())

    assert unsent_remainder(caught.value) is None
