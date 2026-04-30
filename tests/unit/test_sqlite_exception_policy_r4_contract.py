from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

import crawler.db.sqlite as sqlite_mod


class _WarnRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def warn_once(self, message: str, **kwargs: Any) -> None:
        self.events.append({"message": message, "kwargs": kwargs})


class _Cursor:
    def __init__(self, row: Any = None) -> None:
        self._row = row

    async def fetchone(self) -> Any:
        return self._row


class _CapabilityRaw:
    def __init__(
        self,
        *,
        sqlite_version: str = "3.45.0",
        json_valid: int = 1,
        returning_row: Any = (1,),
        returning_error: Exception | None = None,
        drop_error: Exception | None = None,
    ) -> None:
        self.sqlite_version = sqlite_version
        self.json_valid = json_valid
        self.returning_row = returning_row
        self.returning_error = returning_error
        self.drop_error = drop_error

    async def execute(self, sql: str, *_args: Any) -> _Cursor:
        if "sqlite_version()" in sql:
            return _Cursor((self.sqlite_version,))
        if "json_valid" in sql:
            return _Cursor((self.json_valid,))
        if "INSERT INTO __codex_returning_probe" in sql:
            if self.returning_error is not None:
                raise self.returning_error
            return _Cursor(self.returning_row)
        if "DROP TABLE IF EXISTS __codex_returning_probe" in sql and self.drop_error is not None:
            raise self.drop_error
        return _Cursor()


def test_open_connection_fails_fast_when_aiosqlite_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sqlite_mod, "aiosqlite", None)

    with pytest.raises(sqlite_mod.SQLiteUnavailable, match="未安装 aiosqlite"):
        asyncio.run(sqlite_mod._open_connection("crawler.db", "public.db"))


def test_sqlite_capability_probe_rejects_old_sqlite_version() -> None:
    raw = _CapabilityRaw(sqlite_version="3.34.1")

    with pytest.raises(sqlite_mod.SQLiteUnavailable, match="版本过低"):
        asyncio.run(sqlite_mod._ensure_sqlite_capabilities(raw))


def test_sqlite_capability_probe_rejects_missing_json1() -> None:
    raw = _CapabilityRaw(json_valid=0)

    with pytest.raises(sqlite_mod.SQLiteUnavailable, match="JSON1"):
        asyncio.run(sqlite_mod._ensure_sqlite_capabilities(raw))


def test_sqlite_capability_probe_rejects_missing_returning_support() -> None:
    raw = _CapabilityRaw(returning_error=RuntimeError("syntax error near RETURNING"))

    with pytest.raises(sqlite_mod.SQLiteUnavailable, match="RETURNING"):
        asyncio.run(sqlite_mod._ensure_sqlite_capabilities(raw))


def test_returning_probe_cleanup_failure_warns_without_masking_success(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(sqlite_mod, "biz", recorder)
    raw = _CapabilityRaw(drop_error=RuntimeError("drop failed"))

    asyncio.run(sqlite_mod._ensure_sqlite_capabilities(raw))

    assert len(recorder.events) == 1
    assert "RETURNING 探针清理失败" in recorder.events[0]["message"]
    assert isinstance(recorder.events[0]["kwargs"]["exc"], RuntimeError)


def test_wal_pragma_failure_warns_and_keeps_connection_usable(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(sqlite_mod, "biz", recorder)

    class _Raw:
        row_factory = None

        async def execute(self, sql: str, *_args: Any) -> _Cursor:
            if "journal_mode=WAL" in sql:
                raise RuntimeError("wal unsupported")
            return _Cursor()

        async def create_function(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    raw = _Raw()

    async def _connect(_target: str) -> _Raw:
        return raw

    async def _noop_capabilities(_raw: Any) -> None:
        return None

    monkeypatch.setattr(sqlite_mod, "aiosqlite", SimpleNamespace(Row=object, connect=_connect))
    monkeypatch.setattr(sqlite_mod, "_ensure_sqlite_capabilities", _noop_capabilities)

    result = asyncio.run(sqlite_mod._open_connection("crawler.db", "public.db"))

    assert result is raw
    assert len(recorder.events) == 1
    assert "SQLite WAL PRAGMA 设置失败" in recorder.events[0]["message"]
    assert recorder.events[0]["kwargs"]["key"] == "sqlite_open:wal_pragma:RuntimeError: wal unsupported"
    assert recorder.events[0]["kwargs"]["设置阶段"] == "wal_pragma"
    assert recorder.events[0]["kwargs"]["失败原因"] == "RuntimeError: wal unsupported"


def test_open_connection_preserves_capability_failure_when_cleanup_close_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(sqlite_mod, "biz", recorder)

    class _Raw:
        row_factory = None

        async def execute(self, *_args: Any, **_kwargs: Any) -> _Cursor:
            return _Cursor()

        async def create_function(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        async def close(self) -> None:
            raise RuntimeError("close failed")

    raw = _Raw()

    async def _connect(_target: str) -> _Raw:
        return raw

    async def _fail_capabilities(_raw: Any) -> None:
        raise sqlite_mod.SQLiteUnavailable("capability failed")

    monkeypatch.setattr(sqlite_mod, "aiosqlite", SimpleNamespace(Row=object, connect=_connect))
    monkeypatch.setattr(sqlite_mod, "_ensure_sqlite_capabilities", _fail_capabilities)

    with pytest.raises(sqlite_mod.SQLiteUnavailable, match="capability failed"):
        asyncio.run(sqlite_mod._open_connection("crawler.db", "public.db"))

    assert len(recorder.events) == 2
    assert "SQLite 能力探针失败" in recorder.events[0]["message"]
    assert recorder.events[0]["kwargs"]["key"] == "sqlite_open:capability_probe:SQLiteUnavailable: capability failed"
    assert recorder.events[0]["kwargs"]["失败原因"] == "SQLiteUnavailable: capability failed"
    assert isinstance(recorder.events[0]["kwargs"]["exc"], sqlite_mod.SQLiteUnavailable)
    assert "SQLite 能力探针失败后的连接清理失败" in recorder.events[1]["message"]
    assert isinstance(recorder.events[1]["kwargs"]["exc"], RuntimeError)


def test_open_connection_warns_with_capability_failure_reason_before_reraising(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(sqlite_mod, "biz", recorder)

    class _Raw:
        row_factory = None

        async def execute(self, *_args: Any, **_kwargs: Any) -> _Cursor:
            return _Cursor()

        async def create_function(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        async def close(self) -> None:
            return None

    raw = _Raw()

    async def _connect(_target: str) -> _Raw:
        return raw

    async def _fail_capabilities(_raw: Any) -> None:
        raise sqlite_mod.SQLiteUnavailable("JSON1 unavailable")

    monkeypatch.setattr(sqlite_mod, "aiosqlite", SimpleNamespace(Row=object, connect=_connect))
    monkeypatch.setattr(sqlite_mod, "_ensure_sqlite_capabilities", _fail_capabilities)

    with pytest.raises(sqlite_mod.SQLiteUnavailable, match="JSON1 unavailable"):
        asyncio.run(sqlite_mod._open_connection("crawler.db", "public.db"))

    assert len(recorder.events) == 1
    assert "SQLite 能力探针失败" in recorder.events[0]["message"]
    assert recorder.events[0]["kwargs"]["key"] == "sqlite_open:capability_probe:SQLiteUnavailable: JSON1 unavailable"
    assert recorder.events[0]["kwargs"]["设置阶段"] == "capability_probe"
    assert recorder.events[0]["kwargs"]["失败原因"] == "SQLiteUnavailable: JSON1 unavailable"
    assert isinstance(recorder.events[0]["kwargs"]["exc"], sqlite_mod.SQLiteUnavailable)


def test_transaction_rolls_back_and_reraises_original_exception() -> None:
    class _Raw:
        in_transaction = False

        def __init__(self) -> None:
            self.calls: list[str] = []

        async def execute(self, sql: str) -> None:
            self.calls.append(sql)

        async def rollback(self) -> None:
            self.calls.append("ROLLBACK")

        async def commit(self) -> None:
            self.calls.append("COMMIT")

    async def _run() -> list[str]:
        raw = _Raw()
        conn = sqlite_mod._SQLiteConn(raw, owner=None)
        with pytest.raises(ValueError, match="business failure"):
            async with conn.transaction():
                raise ValueError("business failure")
        return raw.calls

    assert asyncio.run(_run()) == ["BEGIN IMMEDIATE", "ROLLBACK"]


def test_transaction_rollback_cleanup_failure_preserves_original_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(sqlite_mod, "biz", recorder)

    class _Raw:
        in_transaction = False

        async def execute(self, _sql: str) -> None:
            return None

        async def rollback(self) -> None:
            raise RuntimeError("rollback failed")

    original = ValueError("business failure")

    async def _run() -> None:
        conn = sqlite_mod._SQLiteConn(_Raw(), owner=None)
        with pytest.raises(ValueError) as caught:
            async with conn.transaction():
                raise original
        assert caught.value is original

    asyncio.run(_run())

    assert len(recorder.events) == 1
    assert "SQLite 事务回滚失败" in recorder.events[0]["message"]
    assert isinstance(recorder.events[0]["kwargs"]["exc"], RuntimeError)
