from __future__ import annotations

import asyncio
import importlib
from types import SimpleNamespace
from typing import Any

import pytest


def _control_module():
    return importlib.import_module("services.dedup.services.scanner_control")


def _make_scanner_with_running(running: dict[str, Any]) -> SimpleNamespace:
    """构造一个带并发锁的 scanner 替身；_running_tasks 注入调用方指定的运行时句柄。"""

    class _TaskStore:
        def __init__(self) -> None:
            self.create_calls = 0

        async def create_task(self, *, scan_target: str, scan_paths: list[str]) -> Any:
            self.create_calls += 1
            return SimpleNamespace(task_id="task-new")

    return SimpleNamespace(
        _task_store=_TaskStore(),
        _cancel_flags={},
        _pause_flags={},
        _pause_events={},
        _scan_stats={},
        _running_tasks=running,
        _start_lock=asyncio.Lock(),
    )


class _LiveTask:
    """asyncio.Task 替身：done() 可控。"""

    def __init__(self, done: bool) -> None:
        self._done = done

    def done(self) -> bool:
        return self._done


@pytest.mark.asyncio
async def test_start_scan_reuses_active_task_instead_of_creating_second() -> None:
    """已有未完成的扫描任务时，再次 start_scan 应复用其 task_id、不新建任务。

    这是重复点击“扫描”会并发起两个任务扫同一库的根因防线。
    """
    control = _control_module()
    scanner = _make_scanner_with_running({"task-active": _LiveTask(done=False)})
    options = SimpleNamespace(scan_target="emby", scan_paths=[])

    task_id = await control.start_scan(scanner, options)

    assert task_id == "task-active"
    assert scanner._task_store.create_calls == 0


@pytest.mark.asyncio
async def test_start_scan_creates_when_previous_task_done() -> None:
    """上一个任务已完成（句柄残留但 done）时，应照常新建任务。"""
    control = _control_module()
    scanner = _make_scanner_with_running({"task-old": _LiveTask(done=True)})
    options = SimpleNamespace(scan_target="emby", scan_paths=[])

    async def _fake_run_scan(*_args: Any, **_kwargs: Any) -> Any:
        async def _dummy() -> None:
            return None

        return _dummy()

    finalize_module = importlib.import_module("services.dedup.services.scanner_finalize")
    created: dict[str, Any] = {}

    def _fake_create_task_logged(coro: Any, *, name: str, log: Any) -> object:
        created["name"] = name
        coro.close()
        return object()

    import pytest as _pytest

    mp = _pytest.MonkeyPatch()
    try:
        mp.setattr(finalize_module, "run_scan", _fake_run_scan)
        mp.setattr(control.core, "create_task_logged", _fake_create_task_logged)
        task_id = await control.start_scan(scanner, options)
    finally:
        mp.undo()

    assert task_id == "task-new"
    assert scanner._task_store.create_calls == 1


@pytest.mark.asyncio
async def test_start_scan_serializes_concurrent_double_click() -> None:
    """并发两次 start_scan（模拟双击）只应创建一个任务，另一次复用。"""
    control = _control_module()
    scanner = _make_scanner_with_running({})
    options = SimpleNamespace(scan_target="emby", scan_paths=[])

    finalize_module = importlib.import_module("services.dedup.services.scanner_finalize")

    async def _fake_run_scan(*_args: Any, **_kwargs: Any) -> Any:
        async def _dummy() -> None:
            return None

        return _dummy()

    def _fake_create_task_logged(coro: Any, *, name: str, log: Any) -> object:
        coro.close()
        # 模拟真实注册：把一个未完成句柄放进 _running_tasks（由 start_scan 负责写入）。
        return _LiveTask(done=False)

    import pytest as _pytest

    mp = _pytest.MonkeyPatch()
    try:
        mp.setattr(finalize_module, "run_scan", _fake_run_scan)
        mp.setattr(control.core, "create_task_logged", _fake_create_task_logged)
        results = await asyncio.gather(
            control.start_scan(scanner, options),
            control.start_scan(scanner, options),
        )
    finally:
        mp.undo()

    assert scanner._task_store.create_calls == 1
    assert results[0] == results[1] == "task-new"
