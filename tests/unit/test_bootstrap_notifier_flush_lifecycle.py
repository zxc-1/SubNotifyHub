from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from bootstrap.lifecycle_hooks import _flush_notifier, shutdown_hooks

pytestmark = pytest.mark.asyncio


async def test_notifier_flush_runs_after_worker_and_before_task_registry_and_http_close():
    # worker 停下后不会再有新通知进聚合器；task_registry 关闭会取消还在等窗口的 flush；
    # http client 关掉后就发不出去了。所以只能排在这两者之间。
    names = [hook.name for hook in shutdown_hooks()]

    assert "notifier: flush" in names
    assert names.index("worker: stop") < names.index("notifier: flush")
    assert names.index("notifier: flush") < names.index("task_registry: shutdown")
    assert names.index("notifier: flush") < names.index("http_client: close")


async def test_flush_notifier_calls_flush_pending():
    calls: list[str] = []

    class _Notifier:
        async def flush_pending(self) -> None:
            calls.append("flush")

    app = FastAPI()
    app.state.notifier = _Notifier()

    await _flush_notifier(app, SimpleNamespace())

    assert calls == ["flush"]


async def test_flush_notifier_skips_notifier_without_buffer():
    # 聚合窗口为 0 时链路里没有 AggregatingNotifier，没有可 flush 的东西。
    app = FastAPI()
    app.state.notifier = object()

    await _flush_notifier(app, SimpleNamespace())


async def test_flush_notifier_gives_up_after_timeout(monkeypatch):
    # 渠道卡住时不能拖住整个退出流程；没发完的组交给 task_registry 关闭时写死信。
    import asyncio

    import bootstrap.lifecycle_hooks as hooks

    class _Stuck:
        async def flush_pending(self) -> None:
            await asyncio.sleep(30)

    monkeypatch.setattr(hooks, "_NOTIFIER_FLUSH_TIMEOUT_SEC", 0.01)
    app = FastAPI()
    app.state.notifier = _Stuck()

    await asyncio.wait_for(_flush_notifier(app, SimpleNamespace()), timeout=2)
