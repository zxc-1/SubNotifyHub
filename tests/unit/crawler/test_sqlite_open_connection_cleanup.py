"""_open_connection 打开途中失败或被取消时，连接要关掉、aiosqlite 线程要退出。

以前 ATTACH 失败、或调用方（停服时的 worker / reaper 循环）在打开途中被取消，连接就丢在那：
aiosqlite 线程不是守护线程，永远卡在取任务上；取消时线程里那条 SQL 还在跑，跑完回调已经关掉的
事件循环，报 RuntimeError: Event loop is closed（CI 里偶发的线程异常就是这个）。
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiosqlite
import pytest

import crawler.db.sqlite as sqlite_mod


def _live_connection_threads() -> set[threading.Thread]:
    return {t for t in threading.enumerate() if isinstance(t, aiosqlite.Connection) and t.is_alive()}


@pytest.fixture
def leaked_threads():
    """记下用例里新冒出来、还活着的 aiosqlite 线程；收尾时停掉，免得修复前的用例把测试进程卡住。"""
    before = _live_connection_threads()

    def _leaked() -> set[threading.Thread]:
        return _live_connection_threads() - before

    yield _leaked
    for thread in _leaked():
        thread._stop_running()  # 只为收尾：被丢下的连接没有别的办法让线程退出
        thread.join(2)


def test_open_connection_closes_connection_when_attach_fails(tmp_path: Path, leaked_threads) -> None:
    missing_dir_db = tmp_path / "missing" / "crawler.db"

    async def _open() -> set[threading.Thread]:
        with pytest.raises(Exception, match="unable to open database"):
            await sqlite_mod._open_connection(str(missing_dir_db), str(tmp_path / "public.db"))
        return leaked_threads()

    assert asyncio.run(_open()) == set()


def test_cancelled_open_closes_connection_before_raising(tmp_path: Path, leaked_threads) -> None:
    async def _cancel_midway() -> tuple[bool, set[threading.Thread]]:
        task = asyncio.create_task(sqlite_mod._open_connection(str(tmp_path / "crawler.db"), str(tmp_path / "public.db")))
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        # 还在事件循环里就检查：连接要由 _open_connection 自己关掉，不能指望循环关闭时顺带收拾
        return task.cancelled(), leaked_threads()

    cancelled, leaked = asyncio.run(_cancel_midway())

    assert cancelled is True
    assert leaked == set()


class _SlowAttachRaw:
    """假连接：ATTACH crawler 卡住，直到用例放行，模拟 SQL 还在 aiosqlite 线程里跑。"""

    row_factory = None

    def __init__(self, release: asyncio.Event, events: list[str]) -> None:
        self._release = release
        self.events = events
        self.closed = False

    async def execute(self, sql: str, *_args: Any) -> None:
        if "AS crawler" in sql:
            self.events.append("attach_crawler_started")
            await self._release.wait()
            self.events.append("attach_crawler_finished")
        return None

    async def create_function(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    async def close(self) -> None:
        self.events.append("closed")
        self.closed = True


def test_cancelled_open_waits_for_in_flight_sql_then_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []

    async def _run() -> asyncio.Task:
        release = asyncio.Event()
        raw = _SlowAttachRaw(release, events)

        async def _connect(_target: str) -> _SlowAttachRaw:
            return raw

        async def _noop_capabilities(_raw: Any) -> None:
            return None

        monkeypatch.setattr(sqlite_mod, "aiosqlite", SimpleNamespace(Row=object, connect=_connect))
        monkeypatch.setattr(sqlite_mod, "_ensure_sqlite_capabilities", _noop_capabilities)

        task = asyncio.create_task(sqlite_mod._open_connection("crawler.db", "public.db"))
        while "attach_crawler_started" not in events:
            await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done(), "调用方被取消时要等线程里的 SQL 跑完，不能立刻丢下连接返回"
        task.cancel()  # 再取消一次也一样
        await asyncio.sleep(0)
        assert not task.done()
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        return task

    task = asyncio.run(_run())

    assert task.cancelled() is True
    assert events == ["attach_crawler_started", "attach_crawler_finished", "closed"]


def test_cancelled_open_close_failure_warns_and_still_cancels(monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[dict[str, Any]] = []
    events: list[str] = []

    class _Recorder:
        def warn_once(self, message: str, **kwargs: Any) -> None:
            warnings.append({"message": message, "kwargs": kwargs})

    class _CloseFailsRaw(_SlowAttachRaw):
        async def close(self) -> None:
            raise OSError("close failed")

    async def _run() -> asyncio.Task:
        release = asyncio.Event()
        raw = _CloseFailsRaw(release, events)

        async def _connect(_target: str) -> _CloseFailsRaw:
            return raw

        async def _noop_capabilities(_raw: Any) -> None:
            return None

        monkeypatch.setattr(sqlite_mod, "biz", _Recorder())
        monkeypatch.setattr(sqlite_mod, "aiosqlite", SimpleNamespace(Row=object, connect=_connect))
        monkeypatch.setattr(sqlite_mod, "_ensure_sqlite_capabilities", _noop_capabilities)

        task = asyncio.create_task(sqlite_mod._open_connection("crawler.db", "public.db"))
        while "attach_crawler_started" not in events:
            await asyncio.sleep(0)
        task.cancel()
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        return task

    task = asyncio.run(_run())

    assert task.cancelled() is True
    assert len(warnings) == 1
    assert "SQLite 连接打开途中被取消" in warnings[0]["message"]
    assert isinstance(warnings[0]["kwargs"]["exc"], OSError)


class _SlowCloseRaw:
    """假连接：关闭卡住，直到用例放行，模拟关闭还在 aiosqlite 线程里跑。"""

    def __init__(self, release: asyncio.Event) -> None:
        self._release = release
        self.close_started = False
        self.closed = False
        self.joined = False

    async def close(self) -> None:
        self.close_started = True
        await self._release.wait()
        self.closed = True

    def is_alive(self) -> bool:
        return not self.joined

    def join(self, _timeout: float | None = None) -> None:
        self.joined = True


def test_cancel_while_closing_after_use_finishes_closing_then_stays_cancelled(monkeypatch: pytest.MonkeyPatch) -> None:
    # 停服取消正好落在用完关连接的时候：要关完、等线程退出再抛取消，不能半路丢下
    async def _run() -> tuple[asyncio.Task, _SlowCloseRaw]:
        raw = _SlowCloseRaw(asyncio.Event())

        async def _open(_db_path: str, _public_db_path: str) -> _SlowCloseRaw:
            return raw

        monkeypatch.setattr(sqlite_mod, "_open_connection", _open)
        facade = sqlite_mod._PoolFacade(SimpleNamespace(db_path="crawler.db", public_db_path="public.db"))

        async def _use() -> None:
            async with facade.acquire():
                pass

        task = asyncio.create_task(_use())
        while not raw.close_started:
            await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done(), "关闭做完之前不能把取消抛出去"
        task.cancel()  # 再取消一次（例如外层超时）也要等关闭做完
        await asyncio.sleep(0)
        assert not task.done()
        raw._release.set()
        await asyncio.gather(task, return_exceptions=True)
        return task, raw

    task, raw = asyncio.run(_run())

    assert task.cancelled() is True
    assert raw.closed is True
    assert raw.joined is True


def test_open_connection_closes_connection_and_keeps_original_error_when_setup_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[bool] = []

    class _Raw:
        row_factory = None

        async def execute(self, sql: str, *_args: Any) -> None:
            if "AS public" in sql:
                raise RuntimeError("attach public failed")
            return None

        async def create_function(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        async def close(self) -> None:
            closed.append(True)

    async def _connect(_target: str) -> _Raw:
        return _Raw()

    monkeypatch.setattr(sqlite_mod, "aiosqlite", SimpleNamespace(Row=object, connect=_connect))

    with pytest.raises(RuntimeError, match="attach public failed"):
        asyncio.run(sqlite_mod._open_connection("crawler.db", "public.db"))

    assert closed == [True]


def test_setup_failure_close_failure_warns_without_masking_original_error(monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[dict[str, Any]] = []

    class _Recorder:
        def warn_once(self, message: str, **kwargs: Any) -> None:
            warnings.append({"message": message, "kwargs": kwargs})

    class _Raw:
        row_factory = None

        async def execute(self, sql: str, *_args: Any) -> None:
            if "AS crawler" in sql:
                raise RuntimeError("attach crawler failed")
            return None

        async def close(self) -> None:
            raise OSError("close failed")

    async def _connect(_target: str) -> _Raw:
        return _Raw()

    monkeypatch.setattr(sqlite_mod, "biz", _Recorder())
    monkeypatch.setattr(sqlite_mod, "aiosqlite", SimpleNamespace(Row=object, connect=_connect))

    with pytest.raises(RuntimeError, match="attach crawler failed"):
        asyncio.run(sqlite_mod._open_connection("crawler.db", "public.db"))

    assert len(warnings) == 1
    assert "SQLite 连接初始化失败后关闭连接也失败" in warnings[0]["message"]
    assert isinstance(warnings[0]["kwargs"]["exc"], OSError)
