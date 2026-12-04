from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from bootstrap.lifecycle_hooks import _NOTIFIER_FLUSH_TIMEOUT_SEC, _close_notifier, shutdown_hooks

pytestmark = pytest.mark.asyncio


async def test_notifier_close_runs_after_worker_and_before_task_registry_and_http_close():
    # worker 停下后不会再有新通知进聚合器；task_registry 关闭会取消还在等窗口的 flush；
    # http client 关掉后就发不出去了。所以只能排在这两者之间。
    names = [hook.name for hook in shutdown_hooks()]

    assert "notifier: close" in names
    assert names.index("worker: stop") < names.index("notifier: close")
    assert names.index("notifier: close") < names.index("task_registry: shutdown")
    assert names.index("notifier: close") < names.index("http_client: close")


async def test_close_notifier_closes_with_the_shutdown_budget():
    # Docker 默认 10 秒后强杀：聚合器限时排空，到点没发完的组记死信，后面的关闭步骤还有时间跑。
    calls: list[float] = []

    class _Notifier:
        async def aclose(self, *, timeout: float) -> None:
            calls.append(timeout)

    app = FastAPI()
    app.state.notifier = _Notifier()

    await _close_notifier(app, SimpleNamespace())

    assert calls == [_NOTIFIER_FLUSH_TIMEOUT_SEC]
    assert _NOTIFIER_FLUSH_TIMEOUT_SEC < 10


async def test_close_notifier_skips_notifier_without_buffer():
    # 聚合窗口为 0 时链路里没有 AggregatingNotifier，没有要排空的东西。
    app = FastAPI()
    app.state.notifier = object()

    await _close_notifier(app, SimpleNamespace(notifier=None))


async def test_close_notifier_gives_up_after_timeout(monkeypatch):
    # 渠道卡住时不能拖住整个退出流程：限时一到就收掉发送任务，没发完的组写死信。
    import asyncio
    import json

    import bootstrap.lifecycle_hooks as hooks
    from notifier import worker_deadletter
    from notifier.notifiers import aggregator
    from settings import runtime

    settings = SimpleNamespace(
        NOTIFIER_AGGREGATE_WINDOW=30.0,
        NOTIFIER_AGGREGATE_MAX_ITEMS=20,
        NOTIFIER_MAX_RETRY=0,
        NOTIFIER_RETRY_BACKOFF_BASE=0,
        NOTIFIER_RETRY_BACKOFF_MAX_SEC=0,
        NOTIFIER_RETRY_JITTER_RATIO=0,
        NOTIFIER_DEADLETTER_DIR=None,
    )
    import tempfile

    settings.NOTIFIER_DEADLETTER_DIR = tempfile.mkdtemp()
    for module in (aggregator, runtime, worker_deadletter):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    monkeypatch.setattr(hooks, "_NOTIFIER_FLUSH_TIMEOUT_SEC", 0.01)

    class _Stuck:
        async def send(self, _content) -> None:
            await asyncio.sleep(30)

    from domain.models import NotificationContent

    notifier = aggregator.AggregatingNotifier(_Stuck())
    await notifier.send(NotificationContent(text="ep1", media_type="Episode", series_name="S", series_id="s1", season_number=1, episode_number=1))
    app = FastAPI()
    app.state.notifier = notifier

    await asyncio.wait_for(_close_notifier(app, SimpleNamespace()), timeout=2)

    from pathlib import Path

    records = [json.loads(line) for f in Path(settings.NOTIFIER_DEADLETTER_DIR).glob("*.jsonl") for line in f.read_text().splitlines()]
    assert [r["payload"]["content"]["text"] for r in records] == ["ep1"]
    assert not notifier._local_tasks
