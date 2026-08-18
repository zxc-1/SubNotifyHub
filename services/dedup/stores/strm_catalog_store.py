"""SQLite-backed STRM catalog store."""

from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Sequence

from core.db.aiosqlite_lifecycle import close_aiosqlite_connection
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger_adapter

from ..models.index import StrmCatalogRow
from .scan_store import _default_db_path, ensure_dedup_index_schema

try:  # pragma: no cover - import guard
    import aiosqlite  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    aiosqlite = None  # type: ignore


logger = get_biz_logger_adapter(__name__)


class StrmCatalogStore:
    """Materialized lookup table for resolving playback identity to STRM rows."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._db_path = str(db_path) if db_path is not None else _default_db_path()

    def _ensure_db_dir(self) -> None:
        db_dir = os.path.dirname(self._db_path)
        if db_dir:
            Path(db_dir).mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[Any]:
        if aiosqlite is None:
            raise ConfigurationError("缺少依赖 aiosqlite：无法使用 STRM catalog SQLite 存储。请安装 requirements 中的 aiosqlite。")
        self._ensure_db_dir()
        conn = await aiosqlite.connect(self._db_path)
        try:
            conn.row_factory = aiosqlite.Row
            await ensure_dedup_index_schema(conn)
            await conn.commit()
            yield conn
        finally:
            try:
                await close_aiosqlite_connection(conn)
            except Exception:
                logger.debug("Failed to close STRM catalog DB connection", exc_info=True)

    async def replace_snapshot(
        self,
        rows: Sequence[StrmCatalogRow],
        *,
        connection: Any | None = None,
    ) -> None:
        """Replace the catalog with a complete snapshot.

        When a caller supplies a connection, writes stay inside that caller's
        transaction.  A savepoint bounds this store's work without committing the
        outer transaction.
        """

        if connection is not None:
            await self._prepare_external_connection(connection)
            savepoint = f"strm_catalog_replace_{uuid.uuid4().hex}"
            await connection.execute(f"SAVEPOINT {savepoint}")
            try:
                await self._replace_snapshot_on_connection(connection, rows)
                await connection.execute(f"RELEASE SAVEPOINT {savepoint}")
            except Exception:
                await connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                await connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                raise
            return

        async with self._connection() as conn:
            await conn.execute("BEGIN")
            try:
                await self._replace_snapshot_on_connection(conn, rows)
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise

    async def resolve(self, playback_identity: str) -> StrmCatalogRow | None:
        identity = str(playback_identity or "").strip()
        if not identity:
            return None
        async with self._connection() as conn:
            cursor = await conn.execute(
                """
                SELECT *
                FROM strm_catalog
                WHERE playback_identity = ?
                ORDER BY strm_path ASC
                LIMIT 1
                """,
                (identity,),
            )
            row = await cursor.fetchone()
        return StrmCatalogRow.from_row(row) if row is not None else None

    async def get_by_path(self, strm_path: str) -> StrmCatalogRow | None:
        path = str(strm_path or "").strip()
        if not path:
            return None
        async with self._connection() as conn:
            cursor = await conn.execute(
                "SELECT * FROM strm_catalog WHERE strm_path = ? LIMIT 1",
                (path,),
            )
            row = await cursor.fetchone()
        return StrmCatalogRow.from_row(row) if row is not None else None

    async def get_by_cloud115_file_id(self, cloud_reference: str) -> StrmCatalogRow | None:
        """Resolve either a playback reference/pickcode or canonical numeric fid."""

        reference = str(cloud_reference or "").strip()
        if not reference:
            return None
        async with self._connection() as conn:
            cursor = await conn.execute(
                """
                SELECT *
                FROM strm_catalog
                WHERE cloud115_reference = ? OR cloud115_file_id = ?
                ORDER BY strm_path ASC
                LIMIT 1
                """,
                (reference, reference),
            )
            row = await cursor.fetchone()
        return StrmCatalogRow.from_row(row) if row is not None else None

    async def _prepare_external_connection(self, conn: Any) -> None:
        if aiosqlite is not None:
            conn.row_factory = aiosqlite.Row
        await ensure_dedup_index_schema(conn)

    async def _replace_snapshot_on_connection(self, conn: Any, rows: Sequence[StrmCatalogRow]) -> None:
        values = [_catalog_row_values(row) for row in rows]
        await conn.execute("DELETE FROM strm_catalog")
        if not values:
            return
        await conn.executemany(
            """
            INSERT INTO strm_catalog (
                strm_path, target_url, playback_identity, cloud115_reference, cloud115_file_id,
                cloud115_parent_cid, ownership_hint, verified_account_identity,
                media_key, loose_key, poster_path, mtime_ns, size_bytes, indexed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )


def _catalog_row_values(row: StrmCatalogRow) -> tuple[Any, ...]:
    return (
        row.strm_path,
        row.target_url,
        row.playback_identity,
        row.cloud115_reference,
        row.cloud115_file_id,
        None if row.cloud115_parent_cid is None else int(row.cloud115_parent_cid),
        row.ownership_hint,
        row.verified_account_identity,
        row.media_key,
        row.loose_key,
        row.poster_path,
        None if row.mtime_ns is None else int(row.mtime_ns),
        int(row.size_bytes),
        row.indexed_at,
    )
