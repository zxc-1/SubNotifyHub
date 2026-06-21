from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from integrations.cloud115 import health


@pytest.mark.asyncio
async def test_cloud115_health_loop_respects_false_string_disabled(monkeypatch) -> None:
    stop_evt = asyncio.Event()
    state = health.Cloud115HealthState()
    warnings_added: list[str] = []
    warnings_removed: list[str] = []

    monkeypatch.setattr(
        health,
        "get_settings",
        lambda: SimpleNamespace(CLOUD115_HEALTHCHECK_ENABLED="false"),
    )

    async def fake_sleep(_seconds: float) -> None:
        stop_evt.set()

    async def fake_check_cookie_once(*, timeout: float) -> tuple[bool, str]:
        raise AssertionError(f"disabled loop should not probe cookie, timeout={timeout}")

    monkeypatch.setattr(health.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(health, "_check_cookie_once", fake_check_cookie_once)

    await health.run_cloud115_cookie_health_loop(
        stop_evt=stop_evt,
        state=state,
        add_warning=warnings_added.append,
        remove_warning=warnings_removed.append,
        notify=None,
    )

    assert state.status == "unknown"
    assert warnings_added == []
    assert warnings_removed == []


@pytest.mark.asyncio
async def test_cloud115_health_service_start_respects_false_string_disabled(monkeypatch) -> None:
    from core.services import cloud115_health as service_module
    from core.task_registry import TaskRegistry

    monkeypatch.setattr(
        service_module,
        "get_settings",
        lambda: SimpleNamespace(CLOUD115_HEALTHCHECK_ENABLED="false"),
    )
    monkeypatch.setattr(
        service_module.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(AssertionError(f"disabled service should not import {name}")),
    )

    app = SimpleNamespace(state=SimpleNamespace(health_warnings=[]))
    service = service_module.Cloud115HealthService(app=app, registry=TaskRegistry())

    await service.start()

    assert service._task is None
    assert not hasattr(app.state, "cloud115_health_state")
