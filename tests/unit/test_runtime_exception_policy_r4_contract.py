from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import services.runtime.usecases as runtime_usecases

ROOT = Path(__file__).resolve().parents[2]
RUNTIME_SOURCE_PATH = ROOT / "services/runtime/usecases.py"


class _LogRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def warn_once(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "warn_once", "msg": msg, "args": args, "key": key, "kwargs": kwargs})

    def warn(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "warn", "msg": msg, "args": args, "key": key, "kwargs": kwargs})

    def fail(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "fail", "msg": msg, "args": args, "key": key, "kwargs": kwargs})

    def detail(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "detail", "msg": msg, "args": args, "key": key, "kwargs": kwargs})

    def run(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "run", "msg": msg, "args": args, "key": key, "kwargs": kwargs})

    def ok(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "ok", "msg": msg, "args": args, "key": key, "kwargs": kwargs})


def _assert_policy_event(
    event: dict[str, Any],
    *,
    level: str,
    key: str,
    site: str,
    reason: str,
    policy: str,
) -> None:
    assert event["level"] == level
    assert event["key"] == key
    assert event["kwargs"]["site"] == site
    assert event["kwargs"]["reason"] == reason
    assert event["kwargs"]["exception_policy"] == policy
    degraded = event["kwargs"]["degraded"]
    assert degraded["source"] == site
    assert degraded["reason"] == reason
    assert degraded["recovered_by"] == "services.runtime.exception_policy"
    assert degraded["impact_scope"] == "runtime_settings"
    json.dumps(event["kwargs"], ensure_ascii=False)


def test_runtime_usecase_declares_r4a_exception_policy_helper() -> None:
    source = RUNTIME_SOURCE_PATH.read_text(encoding="utf-8")

    assert "def _runtime_policy_log_kwargs(" in source
    assert "runtime hot apply=degrade-with-log" in source
    assert "task stop cleanup=best-effort" in source
    assert "build_degraded_context(" in source


@pytest.mark.asyncio
async def test_stop_task_failed_task_logs_best_effort_policy_fields() -> None:
    recorder = _LogRecorder()

    async def _boom() -> None:
        raise RuntimeError("task failed")

    task = asyncio.create_task(_boom())
    await asyncio.sleep(0)

    await runtime_usecases.stop_task(task, log=recorder)

    assert len(recorder.events) == 1
    _assert_policy_event(
        recorder.events[0],
        level="warn_once",
        key="services.runtime.stop_task:task_finished_with_error",
        site="services.runtime.stop_task.wait_for",
        reason="task_finished_with_error",
        policy="best-effort",
    )


@pytest.mark.asyncio
async def test_stop_task_treats_cancelled_task_as_stopped_without_bubbling_cancellederror() -> None:
    recorder = _LogRecorder()

    async def _sleep_forever() -> None:
        await asyncio.sleep(60)

    task = asyncio.create_task(_sleep_forever())

    await runtime_usecases.stop_task(task, timeout=0.01, log=recorder)

    assert task.done()
    assert task.cancelled()
    assert recorder.events == []


@pytest.mark.asyncio
async def test_stop_task_propagates_outer_cancellation() -> None:
    recorder = _LogRecorder()

    async def _sleep_forever() -> None:
        await asyncio.sleep(60)

    task = asyncio.create_task(_sleep_forever())
    stopper = asyncio.create_task(runtime_usecases.stop_task(task, timeout=5.0, log=recorder))
    await asyncio.sleep(0)

    stopper.cancel()

    with pytest.raises(asyncio.CancelledError):
        await stopper

    assert recorder.events == []
    await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_apply_tg_polling_unexpected_failure_degrades_with_policy_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _LogRecorder()
    monkeypatch.setattr(runtime_usecases, "get_settings", lambda: (_ for _ in ()).throw(RuntimeError("settings unavailable")))

    await runtime_usecases.apply_tg_polling(SimpleNamespace(state=SimpleNamespace()), ["TG_BOT_TOKEN"], log=recorder)

    warn_events = [event for event in recorder.events if event["level"] == "warn"]
    assert len(warn_events) == 1
    _assert_policy_event(
        warn_events[0],
        level="warn",
        key="services.runtime.apply_tg_polling:tg_polling_apply_failed",
        site="services.runtime.apply_tg_polling",
        reason="tg_polling_apply_failed",
        policy="degrade-with-log",
    )
