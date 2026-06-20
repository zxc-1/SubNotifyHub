from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI


class _Worker:
    def __init__(self) -> None:
        self.stopped = False

    async def enqueue(self, _content):  # type: ignore[no-untyped-def]
        return None

    async def stop(self) -> None:
        self.stopped = True


def test_shutdown_clears_forward_bridge_enqueue_binding_for_stopped_worker(monkeypatch) -> None:
    import asyncio

    from bootstrap.lifecycle_hooks import _set_forward_bridge_enqueue, _stop_worker
    from notifier import mediahelp_notify

    monkeypatch.setattr(mediahelp_notify, "_enqueue_func", None)

    app = FastAPI()
    worker = _Worker()
    app.state.notifier_worker = worker
    bag = SimpleNamespace(worker=worker)

    asyncio.run(_set_forward_bridge_enqueue(app, bag))
    assert mediahelp_notify._enqueue_func == worker.enqueue

    asyncio.run(_stop_worker(app, bag))

    assert worker.stopped is True
    assert mediahelp_notify._enqueue_func is None


def test_shutdown_clears_forward_bridge_enqueue_binding_when_app_state_worker_missing(monkeypatch) -> None:
    import asyncio

    from bootstrap.lifecycle_hooks import _set_forward_bridge_enqueue, _stop_worker
    from notifier import mediahelp_notify

    monkeypatch.setattr(mediahelp_notify, "_enqueue_func", None)

    app = FastAPI()
    worker = _Worker()
    bag = SimpleNamespace(worker=worker)

    asyncio.run(_set_forward_bridge_enqueue(app, bag))
    assert mediahelp_notify._enqueue_func == worker.enqueue

    asyncio.run(_stop_worker(app, bag))

    assert worker.stopped is True
    assert mediahelp_notify._enqueue_func is None
    assert bag.forward_bridge_enqueue is None


def test_shutdown_clears_forward_bridge_enqueue_after_worker_hot_replace(monkeypatch) -> None:
    import asyncio

    from bootstrap.lifecycle_hooks import _set_forward_bridge_enqueue, _stop_worker
    from notifier import mediahelp_notify

    monkeypatch.setattr(mediahelp_notify, "_enqueue_func", None)

    app = FastAPI()
    old_worker = _Worker()
    new_worker = _Worker()
    app.state.notifier_worker = old_worker
    bag = SimpleNamespace(worker=old_worker)

    asyncio.run(_set_forward_bridge_enqueue(app, bag))
    app.state.notifier_worker = new_worker
    mediahelp_notify.set_enqueue_func(new_worker.enqueue)

    asyncio.run(_stop_worker(app, bag))

    assert old_worker.stopped is False
    assert new_worker.stopped is True
    assert mediahelp_notify._enqueue_func is None


def test_shutdown_clears_task_registry_port_binding(monkeypatch) -> None:
    import asyncio

    from bootstrap.lifecycle_hooks import _shutdown_task_registry
    from core.task_registry import TaskRegistry
    from ports import task_registry as task_registry_port

    monkeypatch.setattr(task_registry_port, "_REG", None)

    app = FastAPI()
    registry = TaskRegistry()
    app.state.task_registry = registry
    task_registry_port.set_task_registry(registry)

    asyncio.run(_shutdown_task_registry(app, SimpleNamespace()))

    assert registry._closed is True
    assert task_registry_port.get_task_registry_optional() is None


def test_shutdown_hooks_clear_app_context_port_binding(monkeypatch) -> None:
    import asyncio

    from bootstrap.lifecycle_hooks import shutdown_hooks
    from ports import app_context

    monkeypatch.setattr(app_context, "_CTX_SINGLETON", None)

    app = FastAPI()
    ctx = SimpleNamespace(name="ctx")
    app.state.ctx = ctx
    app_context.set_ctx(ctx)

    hook = next(hook for hook in shutdown_hooks() if hook.name == "app_context: clear")
    asyncio.run(hook.fn(app, SimpleNamespace()))

    assert app_context.get_ctx_optional() is None


def test_shutdown_app_context_cleanup_does_not_clear_newer_binding(monkeypatch) -> None:
    import asyncio

    from bootstrap.lifecycle_hooks import shutdown_hooks
    from ports import app_context

    monkeypatch.setattr(app_context, "_CTX_SINGLETON", None)

    app = FastAPI()
    old_ctx = SimpleNamespace(name="old")
    new_ctx = SimpleNamespace(name="new")
    app.state.ctx = old_ctx
    app_context.set_ctx(new_ctx)

    hook = next(hook for hook in shutdown_hooks() if hook.name == "app_context: clear")
    asyncio.run(hook.fn(app, SimpleNamespace()))

    assert app_context.get_ctx_optional() is new_ctx


def test_shutdown_settings_provider_cleanup_uses_expected_binding(monkeypatch) -> None:
    import asyncio

    from bootstrap.lifecycle_hooks import shutdown_hooks
    from ports import settings_provider

    monkeypatch.setattr(settings_provider, "_PROVIDER_SINGLETON", None)

    def app_provider():
        return "app-settings"

    def newer_provider():
        return "newer-settings"

    hook = next(hook for hook in shutdown_hooks() if hook.name == "settings_provider: clear")

    settings_provider.set_settings_provider(app_provider)
    asyncio.run(hook.fn(FastAPI(), SimpleNamespace(settings_provider=app_provider)))

    assert settings_provider._PROVIDER_SINGLETON is None

    settings_provider.set_settings_provider(newer_provider)
    asyncio.run(hook.fn(FastAPI(), SimpleNamespace(settings_provider=app_provider)))

    assert settings_provider.get_settings_provider() is newer_provider
