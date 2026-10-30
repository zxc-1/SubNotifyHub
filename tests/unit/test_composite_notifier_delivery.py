"""多渠道发送（CompositeNotifier）：说不准有没有发出去时不能让 worker 整条重发。

- 单个渠道超时：请求可能已经到了下游，按送达不明处理（以前是裸 TimeoutError，worker 当本地 IO 错误重试）
- require_all：已经有渠道发成功、后面的渠道失败时整条重发会让成功的渠道再收一条

下游渠道用假的（只记调用、按需失败）；CompositeNotifier、worker 重试、死信都走真实代码。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from domain.models import NotificationContent
from notifier.errors import RetryableNotifyError, is_delivery_unknown, should_retry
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
