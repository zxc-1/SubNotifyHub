from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


class _Log:
    def warn(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
        return None


class _OldWorker:
    def __init__(self) -> None:
        self.stopped = False

    async def enqueue(self, _content: Any) -> None:
        return None

    async def stop(self) -> None:
        self.stopped = True


@pytest.mark.asyncio
async def test_apply_runtime_settings_clears_forward_bridge_enqueue_when_new_worker_start_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    from notifier import mediahelp_notify
    from ports import app_context
    from services.runtime import usecases

    # apply_runtime_settings 重新暴露上下文时会把这里的替身 ctx 设成进程级上下文（expose_ctx → set_ctx），用例结束时还原
    monkeypatch.setattr(app_context, "_CTX_SINGLETON", None)

    old_worker = _OldWorker()
    mediahelp_notify.set_enqueue_func(old_worker.enqueue)

    class _FailingWorker:
        def __init__(self, _handler: Any) -> None:
            self.enqueue = lambda _content: None

        async def start(self) -> None:
            raise RuntimeError("worker boom")

    async def _skip_tg_polling(_app: Any, _changed_keys: list[str], *, log: Any = None) -> None:
        return None

    monkeypatch.setattr(usecases, "NotificationWorker", _FailingWorker)
    monkeypatch.setattr(usecases, "apply_tg_polling", _skip_tg_polling)

    app = SimpleNamespace(
        state=SimpleNamespace(
            notifier_worker=old_worker,
            notifier_handler=object(),
            ctx=SimpleNamespace(notifier_worker=old_worker),
        )
    )

    result = await usecases.apply_runtime_settings(app, ["NOTIFIER_MAX_QUEUE_SIZE"], log=_Log())

    assert result.ok is False
    assert result.failures == ["worker_start_failed"]
    assert old_worker.stopped is True
    assert mediahelp_notify._enqueue_func is None
    assert app.state.notifier_worker is None
    assert app.state.ctx.notifier_worker is None
