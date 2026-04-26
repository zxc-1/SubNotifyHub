from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import core.services.dashboard_health as dashboard_health


class _WarnRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def warn_once(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append(
            {
                "msg": msg,
                "args": args,
                "key": key,
                "kwargs": kwargs,
            }
        )


def _assert_warn_event(
    event: dict[str, Any],
    *,
    expected_key: str,
    expected_site: str,
    expected_reason: str,
) -> None:
    assert event["key"] == expected_key
    assert event["kwargs"]["site"] == expected_site
    assert event["kwargs"]["reason"] == expected_reason
    degraded = event["kwargs"]["degraded"]
    assert isinstance(degraded, dict)
    assert degraded["source"] == expected_site
    assert degraded["reason"] == expected_reason
    assert degraded["recovered_by"] == "dashboard_health.warn_once"
    assert degraded["impact_scope"] == "dashboard_health"
    assert degraded.get("detail", "") == ""
    json.dumps(event["kwargs"], ensure_ascii=False)


def test_init_state_warn_uses_dashboard_owner_fields(monkeypatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dashboard_health, "logger", recorder)

    dashboard_health._init_state(SimpleNamespace())

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="dashboard_health:init_state_failed",
        expected_site="dashboard_health._init_state",
        expected_reason="state_init_failed",
    )


def test_run_once_warn_uses_state_store_owner_fields(monkeypatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dashboard_health, "logger", recorder)

    class _State:
        def __init__(self) -> None:
            object.__setattr__(self, "dashboard_health", {"updated_at": "", "services": {}})

        def __setattr__(self, name: str, value: Any) -> None:
            if name == "dashboard_health":
                raise RuntimeError("store failed")
            object.__setattr__(self, name, value)

    async def _ok(*_args, **_kwargs):
        return True, "", 1

    monkeypatch.setattr(dashboard_health, "_check_emby", _ok)
    monkeypatch.setattr(dashboard_health, "_check_telegram", _ok)
    monkeypatch.setattr(dashboard_health, "_check_cloud115", _ok)
    monkeypatch.setattr(dashboard_health, "_check_mediahelp", _ok)
    monkeypatch.setattr(
        dashboard_health,
        "get_settings",
        lambda: SimpleNamespace(
            EMBY_BASE_URL="",
            EMBY_API_KEY="",
            TG_BOT_TOKEN="",
            CLOUD115_COOKIE="",
        ),
    )

    asyncio.run(dashboard_health.run_once(SimpleNamespace(state=_State())))

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="dashboard_health:state_store_failed",
        expected_site="dashboard_health.run_once.store_state",
        expected_reason="state_store_failed",
    )
    assert "_update_service" not in recorder.events[0]["msg"]
    assert "store_state" in recorder.events[0]["msg"]


def test_start_warn_uses_interval_override_owner_fields(monkeypatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dashboard_health, "logger", recorder)
    monkeypatch.setattr(dashboard_health, "env_float", lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("bad interval")))

    class _Registry:
        async def create_task(self, coro, *, name: str) -> None:
            del name
            coro.close()

    svc = dashboard_health.DashboardHealthService(app=SimpleNamespace(state=SimpleNamespace()), registry=_Registry())

    asyncio.run(svc.start())

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="dashboard_health:interval_override_failed",
        expected_site="dashboard_health.start.interval_override",
        expected_reason="interval_override_failed",
    )
    assert "__init__" not in recorder.events[0]["msg"]
    assert "interval_override" in recorder.events[0]["msg"]


def test_start_warn_uses_first_run_owner_fields(monkeypatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dashboard_health, "logger", recorder)
    monkeypatch.setattr(dashboard_health, "env_float", lambda *_args, **_kwargs: 60.0)

    svc = dashboard_health.DashboardHealthService(
        app=SimpleNamespace(state=SimpleNamespace()),
        registry=None,  # type: ignore[arg-type]
    )

    async def _boom(_app):
        svc._stop_evt.set()
        raise RuntimeError("first run failed")

    monkeypatch.setattr(dashboard_health, "run_once", _boom)

    class _Registry:
        async def create_task(self, coro, *, name: str) -> None:
            del name
            await coro

    svc._reg = _Registry()

    asyncio.run(svc.start())

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="dashboard_health:first_run_failed",
        expected_site="dashboard_health.start.first_run",
        expected_reason="first_run_failed",
    )


def test_start_warn_uses_periodic_run_owner_fields(monkeypatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dashboard_health, "logger", recorder)
    monkeypatch.setattr(dashboard_health, "env_float", lambda *_args, **_kwargs: 60.0)

    svc = dashboard_health.DashboardHealthService(
        app=SimpleNamespace(state=SimpleNamespace()),
        registry=None,  # type: ignore[arg-type]
    )
    calls = {"count": 0}

    async def _run_once(_app):
        calls["count"] += 1
        if calls["count"] == 2:
            svc._stop_evt.set()
            raise RuntimeError("periodic run failed")
        return {"services": {}}

    async def _wait_for(_awaitable, timeout):
        del timeout
        _awaitable.close()
        raise asyncio.TimeoutError

    monkeypatch.setattr(dashboard_health, "run_once", _run_once)
    monkeypatch.setattr(dashboard_health.asyncio, "wait_for", _wait_for)

    class _Registry:
        async def create_task(self, coro, *, name: str) -> None:
            del name
            await coro

    svc._reg = _Registry()

    asyncio.run(svc.start())

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="dashboard_health:periodic_run_failed",
        expected_site="dashboard_health.start.periodic_run",
        expected_reason="periodic_run_failed",
    )


def test_stop_warn_uses_stop_signal_owner_fields(monkeypatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dashboard_health, "logger", recorder)

    class _StopEvent:
        def set(self) -> None:
            raise RuntimeError("stop failed")

    svc = dashboard_health.DashboardHealthService(
        app=SimpleNamespace(state=SimpleNamespace()),
        registry=None,  # type: ignore[arg-type]
    )
    svc._stop_evt = _StopEvent()  # type: ignore[assignment]

    asyncio.run(svc.stop())

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="dashboard_health:stop_signal_failed",
        expected_site="dashboard_health.stop.set_event",
        expected_reason="stop_signal_failed",
    )
    assert "__init__" not in recorder.events[0]["msg"]
    assert "set_event" in recorder.events[0]["msg"]
