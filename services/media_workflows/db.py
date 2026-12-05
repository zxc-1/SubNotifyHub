"""Short serialized transactions on a checked, explicitly initialized SQLite file."""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager, contextmanager
from logging import getLogger
from pathlib import Path
from sqlite3 import SQLITE_BUSY, SQLITE_LOCKED, OperationalError, Row

import aiosqlite

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.migrations import check_schema


@contextmanager
def _translate_contention():
    try:
        yield
    except OperationalError as error:
        # Extended SQLite result codes carry the primary code in the low byte.
        if getattr(error, "sqlite_errorcode", 0) & 0xFF in {SQLITE_BUSY, SQLITE_LOCKED}:
            raise MediaWorkflowError("MEDIA_DB_BUSY", "The media database is temporarily busy", retryable=True) from None
        raise


class SqlTransaction:
    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn
        self._after_commit: list[Callable[[], None]] = []

    def on_commit(self, callback: Callable[[], None]) -> None:
        self._after_commit.append(callback)

    @asynccontextmanager
    async def savepoint(self) -> AsyncIterator["SqlTransaction"]:
        child = SqlTransaction(self._conn)
        await self.execute("SAVEPOINT media_item")
        try:
            yield child
        except BaseException:
            await self.execute("ROLLBACK TO media_item")
            raise
        finally:
            await self.execute("RELEASE media_item")
        self._after_commit.extend(child._after_commit)

    def publish(self) -> None:
        for callback in self._after_commit:
            try:
                callback()
            except Exception as exc:
                # Projection is best effort. The committed event remains authoritative.
                getLogger(__name__).warning("Media event projection failed (%s)", type(exc).__name__)

    async def execute(self, sql: str, parameters: Sequence = ()) -> int:
        async with self._conn.execute(sql, parameters) as cursor:
            return cursor.rowcount

    async def fetchone(self, sql: str, parameters: Sequence = ()) -> Row | None:
        async with self._conn.execute(sql, parameters) as cursor:
            return await cursor.fetchone()

    async def fetchall(self, sql: str, parameters: Sequence = ()) -> list[Row]:
        async with self._conn.execute(sql, parameters) as cursor:
            return list(await cursor.fetchall())


class Db:
    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn
        self._lock = asyncio.Lock()
        self._functions: set[str] = set()

    @classmethod
    async def open(cls, path: Path) -> "Db":
        path = Path(path)
        await check_schema(path)
        conn = await aiosqlite.connect(path.resolve().as_uri() + "?mode=rw", uri=True, isolation_level=None)
        try:
            conn.row_factory = Row
            for pragma in ("foreign_keys=ON", "busy_timeout=5000", "journal_mode=WAL"):
                async with conn.execute(f"PRAGMA {pragma}"):
                    pass
            return cls(conn)
        except BaseException:
            await conn.close()
            raise

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[SqlTransaction]:
        async with self._lock:
            tx = SqlTransaction(self._conn)
            with _translate_contention():
                try:
                    await tx.execute("BEGIN IMMEDIATE")
                    yield tx
                    await self._conn.commit()
                except BaseException:
                    await self._conn.rollback()
                    raise
        tx.publish()

    async def register_function(self, name: str, num_params: int, func: Callable) -> None:
        """Make a deterministic Python function callable from SQL on this connection; registering it again does nothing."""
        async with self._lock:
            if name not in self._functions:
                await self._conn.create_function(name, num_params, func, deterministic=True)
                self._functions.add(name)

    async def execute(self, sql: str, parameters: Sequence = ()) -> int:
        async with self.transaction() as tx:
            return await tx.execute(sql, parameters)

    async def fetchone(self, sql: str, parameters: Sequence = ()) -> Row | None:
        async with self._lock:
            with _translate_contention():
                return await SqlTransaction(self._conn).fetchone(sql, parameters)

    async def fetchall(self, sql: str, parameters: Sequence = ()) -> list[Row]:
        async with self._lock:
            with _translate_contention():
                return await SqlTransaction(self._conn).fetchall(sql, parameters)

    async def close(self) -> None:
        async with self._lock:
            await self._conn.close()
