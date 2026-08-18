"""SQLite-backed materialized duplicate result index store."""

from __future__ import annotations

import json
import math
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Sequence

from core.db.aiosqlite_lifecycle import close_aiosqlite_connection
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger_adapter

from ..models.index import GroupPage, GroupPageQuery, IndexedFile, IndexedGroup, IndexedGroupDetail, IndexState
from ..models.media import DuplicateGroup
from .scan_store import _default_db_path, ensure_dedup_index_schema

try:  # pragma: no cover - import guard
    import aiosqlite  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    aiosqlite = None  # type: ignore


logger = get_biz_logger_adapter(__name__)

SORT_COLUMNS = {
    "reclaimable_size": "reclaimable_size",
    "file_count": "file_count",
    "score_diff": "(best_score - worst_score)",
    "total_size": "total_size",
}
_VALID_STATES = {"building", "ready", "failed", "stale"}
_GROUP_PAYLOAD_EXPLICIT = {
    "task_id",
    "group_id",
    "media_title",
    "media_id",
    "media_type",
    "match_type",
    "file_count",
    "total_size",
    "reclaimable_size",
    "recommended_file_id",
    "best_score",
    "worst_score",
    "poster_path",
    "payload_json",
    "files",
}
_FILE_PAYLOAD_EXPLICIT = {
    "task_id",
    "group_id",
    "file_id",
    "path",
    "name",
    "size",
    "size_bytes",
    "data_source",
    "parent_id",
    "parent_cid",
    "is_recommended",
    "sha1",
    "payload_json",
    "provenance",
    "provenance_json",
}


class ResultIndexStore:
    """Materialized duplicate groups/files store used by SQL-backed readers."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._db_path = str(db_path) if db_path is not None else _default_db_path()

    def _ensure_db_dir(self) -> None:
        db_dir = os.path.dirname(self._db_path)
        if db_dir:
            Path(db_dir).mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[Any]:
        if aiosqlite is None:
            raise ConfigurationError("缺少依赖 aiosqlite：无法使用 dedup result index SQLite 存储。请安装 requirements 中的 aiosqlite。")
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
                logger.debug("Failed to close dedup result index DB connection", exc_info=True)

    async def list_groups(self, query: GroupPageQuery) -> GroupPage:
        page, page_size, sort_by, sort_order = _validate_page_query(query)
        async with self._connection() as conn:
            task_id = await self._resolve_task_id(conn, query.task_id)
            if task_id is None:
                return GroupPage(
                    items=[],
                    total_count=0,
                    page=page,
                    page_size=page_size,
                    total_pages=0,
                    index_status="stale",
                    task_id=None,
                )

            where_sql, params = _group_filter_sql(
                task_id,
                media_type=query.media_type,
                match_type=query.match_type,
                path_filter=query.path_filter,
            )
            count_cursor = await conn.execute(f"SELECT COUNT(*) AS total_count FROM dedup_result_groups AS g WHERE {where_sql}", params)
            count_row = await count_cursor.fetchone()
            total_count = int(count_row["total_count"] if hasattr(count_row, "keys") else count_row[0])

            offset = (page - 1) * page_size
            order_expr = SORT_COLUMNS[sort_by]
            data_cursor = await conn.execute(
                f"""
                SELECT g.*
                FROM dedup_result_groups AS g
                WHERE {where_sql}
                ORDER BY {order_expr} {sort_order.upper()}, group_id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            )
            rows = await data_cursor.fetchall()
            state = await self._state_on_connection(conn, task_id)
        return GroupPage(
            items=[IndexedGroup.from_row(row) for row in rows],
            total_count=total_count,
            page=page,
            page_size=page_size,
            total_pages=math.ceil(total_count / page_size) if total_count else 0,
            index_status=state.status,
            task_id=task_id,
        )

    async def get_group(self, task_id: str, group_id: str) -> IndexedGroupDetail | None:
        normalized_task_id = _normalize_task_id(task_id)
        normalized_group_id = str(group_id or "").strip()
        if normalized_task_id is None or not normalized_group_id:
            return None
        async with self._connection() as conn:
            group_cursor = await conn.execute(
                "SELECT * FROM dedup_result_groups WHERE task_id = ? AND group_id = ? LIMIT 1",
                (normalized_task_id, normalized_group_id),
            )
            group_row = await group_cursor.fetchone()
            if group_row is None:
                return None
            file_cursor = await conn.execute(
                """
                SELECT *
                FROM dedup_result_files
                WHERE task_id = ? AND group_id = ?
                ORDER BY file_id ASC
                """,
                (normalized_task_id, normalized_group_id),
            )
            file_rows = await file_cursor.fetchall()
        return IndexedGroupDetail(
            group=IndexedGroup.from_row(group_row),
            files=tuple(IndexedFile.from_row(row) for row in file_rows),
        )

    async def get_file(self, task_id: str | None, file_id: str) -> IndexedFile | None:
        normalized_file_id = str(file_id or "").strip()
        if not normalized_file_id:
            return None
        async with self._connection() as conn:
            resolved_task_id = await self._resolve_task_id(conn, task_id)
            if resolved_task_id is None:
                return None
            cursor = await conn.execute(
                "SELECT * FROM dedup_result_files WHERE task_id = ? AND file_id = ? LIMIT 1",
                (resolved_task_id, normalized_file_id),
            )
            row = await cursor.fetchone()
        return IndexedFile.from_row(row) if row is not None else None

    async def mark_file_cleaned(self, task_id: str | None, file_id: str, *, plan_id: str) -> None:
        normalized_file_id = str(file_id or "").strip()
        if not normalized_file_id:
            return
        async with self._connection() as conn:
            resolved_task_id = await self._resolve_task_id(conn, task_id)
            if resolved_task_id is None:
                return
            await conn.execute("BEGIN")
            try:
                state = await self._state_on_connection(conn, resolved_task_id)
                if state.status != "ready":
                    await conn.rollback()
                    return
                file_cursor = await conn.execute(
                    "SELECT * FROM dedup_result_files WHERE task_id = ? AND file_id = ? LIMIT 1",
                    (resolved_task_id, normalized_file_id),
                )
                file_row = await file_cursor.fetchone()
                if file_row is None:
                    await conn.rollback()
                    return
                group_id = str(file_row["group_id"])
                await conn.execute(
                    "DELETE FROM dedup_result_files WHERE task_id = ? AND file_id = ?",
                    (resolved_task_id, normalized_file_id),
                )
                group_cursor = await conn.execute(
                    "SELECT * FROM dedup_result_groups WHERE task_id = ? AND group_id = ? LIMIT 1",
                    (resolved_task_id, group_id),
                )
                group_row = await group_cursor.fetchone()
                if group_row is not None:
                    remaining_cursor = await conn.execute(
                        """
                        SELECT *
                        FROM dedup_result_files
                        WHERE task_id = ? AND group_id = ?
                        ORDER BY file_id ASC
                        """,
                        (resolved_task_id, group_id),
                    )
                    remaining_rows = await remaining_cursor.fetchall()
                    if len(remaining_rows) < 2:
                        await conn.execute(
                            "DELETE FROM dedup_result_files WHERE task_id = ? AND group_id = ?",
                            (resolved_task_id, group_id),
                        )
                        await conn.execute(
                            "DELETE FROM dedup_result_groups WHERE task_id = ? AND group_id = ?",
                            (resolved_task_id, group_id),
                        )
                    else:
                        remaining_files = [IndexedFile.from_row(row) for row in remaining_rows]
                        recommended_file = max(
                            remaining_files,
                            key=lambda item: (_indexed_file_quality_score(item), item.size),
                        )
                        recommended_file_id = recommended_file.file_id
                        scores = [_indexed_file_quality_score(item) for item in remaining_files]
                        total_size = sum(item.size for item in remaining_files)
                        reclaimable_size = total_size - recommended_file.size
                        await conn.execute(
                            """
                            UPDATE dedup_result_groups
                            SET file_count = ?, total_size = ?, reclaimable_size = ?, recommended_file_id = ?, best_score = ?, worst_score = ?
                            WHERE task_id = ? AND group_id = ?
                            """,
                            (
                                len(remaining_files),
                                total_size,
                                reclaimable_size,
                                recommended_file_id,
                                max(scores),
                                min(scores),
                                resolved_task_id,
                                group_id,
                            ),
                        )
                        await conn.execute(
                            """
                            UPDATE dedup_result_files
                            SET is_recommended = CASE WHEN file_id = ? THEN 1 ELSE 0 END
                            WHERE task_id = ? AND group_id = ?
                            """,
                            (recommended_file_id, resolved_task_id, group_id),
                        )
                else:
                    await conn.execute(
                        "DELETE FROM dedup_result_files WHERE task_id = ? AND group_id = ?",
                        (resolved_task_id, group_id),
                    )
                group_count, file_count = await _count_snapshot_rows(conn, resolved_task_id)
                await _write_ready_state(conn, resolved_task_id, group_count=group_count, file_count=file_count)
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise

    async def replace_task_snapshot(
        self,
        task_id: str,
        groups: Sequence[DuplicateGroup],
        *,
        connection: Any | None = None,
    ) -> None:
        if connection is not None:
            await self._prepare_external_connection(connection)
            savepoint = f"dedup_result_replace_{uuid.uuid4().hex}"
            await connection.execute(f"SAVEPOINT {savepoint}")
            try:
                await self._replace_task_snapshot_on_connection(connection, task_id, groups)
                await connection.execute(f"RELEASE SAVEPOINT {savepoint}")
            except Exception as exc:
                await connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                await connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                await self._mark_failed_best_effort(connection, task_id, exc, commit=False)
                raise
            return

        async with self._connection() as conn:
            await conn.execute("BEGIN")
            try:
                await self._replace_task_snapshot_on_connection(conn, task_id, groups)
                await conn.commit()
            except Exception as exc:
                await conn.rollback()
                await self._mark_failed_best_effort(conn, task_id, exc, commit=True)
                raise

    async def mark_state(self, task_id: str, status: str, *, error_code: str = "") -> None:
        normalized_task_id = _require_task_id(task_id)
        normalized_status = _normalize_status(status)
        async with self._connection() as conn:
            if normalized_status == "building":
                await _write_building_state(conn, normalized_task_id)
            elif normalized_status == "ready":
                group_count, file_count = await _count_snapshot_rows(conn, normalized_task_id)
                await _write_ready_state(conn, normalized_task_id, group_count=group_count, file_count=file_count)
            elif normalized_status == "failed":
                await _write_failed_state(conn, normalized_task_id, error_code=error_code or "manual_failed", error_message="")
            else:
                await _write_stale_state(conn, normalized_task_id)
            await conn.commit()

    async def state(self, task_id: str | None) -> IndexState:
        async with self._connection() as conn:
            resolved_task_id = await self._resolve_task_id(conn, task_id)
            if resolved_task_id is None:
                return IndexState.stale(None)
            return await self._state_on_connection(conn, resolved_task_id)

    async def _prepare_external_connection(self, conn: Any) -> None:
        if aiosqlite is not None:
            conn.row_factory = aiosqlite.Row
        await ensure_dedup_index_schema(conn)

    async def _resolve_task_id(self, conn: Any, task_id: str | None) -> str | None:
        normalized = _normalize_task_id(task_id)
        if normalized is not None:
            return normalized
        cursor = await conn.execute(
            """
            SELECT task_id
            FROM dedup_index_state
            WHERE status = 'ready'
            ORDER BY COALESCE(built_at, started_at, '') DESC, task_id DESC
            LIMIT 1
            """
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return str(row["task_id"] if hasattr(row, "keys") else row[0])

    async def _state_on_connection(self, conn: Any, task_id: str) -> IndexState:
        cursor = await conn.execute(
            "SELECT * FROM dedup_index_state WHERE task_id = ? LIMIT 1",
            (task_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return IndexState.stale(task_id)
        return IndexState.from_row(row)

    async def _replace_task_snapshot_on_connection(self, conn: Any, task_id: str, groups: Sequence[DuplicateGroup]) -> None:
        normalized_task_id = _require_task_id(task_id)
        await _write_building_state(conn, normalized_task_id)
        group_rows, file_rows = _snapshot_rows(normalized_task_id, groups)
        await conn.execute("DELETE FROM dedup_result_files WHERE task_id = ?", (normalized_task_id,))
        await conn.execute("DELETE FROM dedup_result_groups WHERE task_id = ?", (normalized_task_id,))
        if group_rows:
            await conn.executemany(
                """
                INSERT INTO dedup_result_groups (
                    task_id, group_id, media_title, media_id, media_type, match_type,
                    file_count, total_size, reclaimable_size, recommended_file_id,
                    best_score, worst_score, poster_path, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                group_rows,
            )
        if file_rows:
            await conn.executemany(
                """
                INSERT INTO dedup_result_files (
                    task_id, group_id, file_id, path, name, size_bytes, data_source,
                    parent_cid, is_recommended, sha1, payload_json, provenance_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                file_rows,
            )
        await _write_ready_state(conn, normalized_task_id, group_count=len(group_rows), file_count=len(file_rows))

    async def _mark_failed_best_effort(self, conn: Any, task_id: str, exc: Exception, *, commit: bool) -> None:
        try:
            await _write_failed_state(
                conn,
                _require_task_id(task_id),
                error_code=exc.__class__.__name__,
                error_message=str(exc),
            )
            if commit:
                await conn.commit()
        except Exception:
            logger.debug("Failed to mark dedup result index state as failed", exc_info=True)


def _normalize_task_id(task_id: str | None) -> str | None:
    if task_id is None:
        return None
    normalized = str(task_id).strip()
    return normalized or None


def _require_task_id(task_id: str) -> str:
    normalized = _normalize_task_id(task_id)
    if normalized is None:
        raise ValueError("task_id must be a non-empty string")
    return normalized


def _normalize_status(status: str) -> str:
    normalized = str(status or "").strip().lower()
    if normalized not in _VALID_STATES:
        raise ValueError(f"invalid index status: {status}")
    return normalized


def _validate_page_query(query: GroupPageQuery) -> tuple[int, int, str, str]:
    try:
        page = int(query.page)
        page_size = int(query.page_size)
    except (TypeError, ValueError) as exc:
        raise ValueError("page and page_size must be integers") from exc
    if page < 1:
        raise ValueError("page must be >= 1")
    if page_size < 1 or page_size > 100:
        raise ValueError("page_size must be between 1 and 100")
    sort_by = str(query.sort_by or "").strip()
    if sort_by not in SORT_COLUMNS:
        raise ValueError(f"unsupported sort_by: {query.sort_by}")
    sort_order = str(query.sort_order or "").strip().lower()
    if sort_order not in {"asc", "desc"}:
        raise ValueError(f"unsupported sort_order: {query.sort_order}")
    return page, page_size, sort_by, sort_order


def _group_filter_sql(task_id: str, *, media_type: str | None, match_type: str | None, path_filter: str | None) -> tuple[str, list[Any]]:
    clauses = ["g.task_id = ?"]
    params: list[Any] = [task_id]
    normalized_media_type = _normalize_media_type(media_type)
    if normalized_media_type:
        clauses.append("g.media_type = ?")
        params.append(normalized_media_type)
    match_values = _normalize_match_type_values(match_type)
    if match_values:
        placeholders = ", ".join("?" for _ in match_values)
        clauses.append(f"g.match_type IN ({placeholders})")
        params.extend(match_values)
    normalized_path_filter = str(path_filter or "").strip().lower()
    if normalized_path_filter:
        clauses.append(
            """
            EXISTS (
                SELECT 1
                FROM dedup_result_files AS f
                WHERE f.task_id = g.task_id
                  AND f.group_id = g.group_id
                  AND LOWER(f.path) LIKE ?
            )
            """
        )
        params.append(f"%{normalized_path_filter}%")
    return " AND ".join(clauses), params


def _normalize_media_type(value: str | None) -> str | None:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    if normalized == "series":
        return "tv"
    return normalized


def _normalize_match_type_values(value: str | None) -> tuple[str, ...]:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return ()
    if normalized in {"similar", "similarity"}:
        return ("similar", "similarity")
    if normalized == "exact":
        return ("exact", "sha1")
    return (normalized,)


def _snapshot_rows(task_id: str, groups: Sequence[DuplicateGroup]) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    group_rows: list[tuple[Any, ...]] = []
    file_rows: list[tuple[Any, ...]] = []
    for group in groups:
        group_data = _object_to_dict(group)
        files = list(getattr(group, "files", group_data.get("files", [])) or [])
        group_id = _string_field(group, group_data, "group_id")
        recommended_file_id = _string_field(group, group_data, "recommended_file_id")
        group_payload = {key: value for key, value in group_data.items() if key not in _GROUP_PAYLOAD_EXPLICIT}
        group_rows.append(
            (
                task_id,
                group_id,
                _string_field(group, group_data, "media_title"),
                _string_field(group, group_data, "media_id"),
                _string_field(group, group_data, "media_type", "movie"),
                _string_field(group, group_data, "match_type", "media_id"),
                _int_field(group, group_data, "file_count", len(files)),
                _int_field(group, group_data, "total_size", 0),
                _int_field(group, group_data, "reclaimable_size", 0),
                recommended_file_id,
                _float_field(group, group_data, "best_score", 0.0),
                _float_field(group, group_data, "worst_score", 0.0),
                _optional_string_field(group, group_data, "poster_path"),
                _json_dumps(group_payload),
            )
        )
        for file_obj in files:
            file_rows.append(_file_row_values(task_id, group_id, recommended_file_id, file_obj))
    return group_rows, file_rows


def _file_row_values(task_id: str, group_id: str, recommended_file_id: str, file_obj: Any) -> tuple[Any, ...]:
    file_data = _object_to_dict(file_obj)
    file_id = _string_field(file_obj, file_data, "file_id")
    parent_cid = _optional_int_field(file_obj, file_data, "parent_id")
    if parent_cid is None:
        # Accept legacy callers that still expose the storage-column name.
        parent_cid = _optional_int_field(file_obj, file_data, "parent_cid")
    provenance = _provenance_field(file_obj, file_data)
    file_payload = {key: value for key, value in file_data.items() if key not in _FILE_PAYLOAD_EXPLICIT}
    is_recommended = bool(_value_for(file_obj, file_data, "is_recommended", False)) or bool(recommended_file_id and file_id == recommended_file_id)
    return (
        task_id,
        group_id,
        file_id,
        _string_field(file_obj, file_data, "path"),
        _string_field(file_obj, file_data, "name"),
        _int_field(file_obj, file_data, "size", 0),
        _string_field(file_obj, file_data, "data_source", "115"),
        parent_cid,
        1 if is_recommended else 0,
        _optional_string_field(file_obj, file_data, "sha1"),
        _json_dumps(file_payload),
        _json_dumps(provenance) if provenance is not None else None,
    )


def _object_to_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        result = to_dict()
        if isinstance(result, dict):
            return dict(result)
    return dict(vars(value)) if hasattr(value, "__dict__") else {}


def _value_for(obj: Any, data: dict[str, Any], name: str, default: Any = None) -> Any:
    if name in data:
        return data[name]
    return getattr(obj, name, default)


def _string_field(obj: Any, data: dict[str, Any], name: str, default: str = "") -> str:
    value = _value_for(obj, data, name, default)
    if value is None:
        return default
    return str(value)


def _optional_string_field(obj: Any, data: dict[str, Any], name: str) -> str | None:
    value = _value_for(obj, data, name, None)
    if value is None:
        return None
    return str(value)


def _int_field(obj: Any, data: dict[str, Any], name: str, default: int) -> int:
    value = _value_for(obj, data, name, default)
    if value is None:
        return default
    return int(value)


def _optional_int_field(obj: Any, data: dict[str, Any], name: str) -> int | None:
    value = _value_for(obj, data, name, None)
    if value is None:
        return None
    return int(value)


def _float_field(obj: Any, data: dict[str, Any], name: str, default: float) -> float:
    value = _value_for(obj, data, name, default)
    if value is None:
        return default
    return float(value)


def _provenance_field(obj: Any, data: dict[str, Any]) -> dict[str, object] | None:
    provenance = _value_for(obj, data, "provenance", None)
    if provenance is None:
        return None
    if not isinstance(provenance, dict):
        raise ValueError("provenance must be a dict when provided")
    return provenance


def _json_dumps(payload: dict[str, object]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _payload_dict(payload_json: str | None) -> dict[str, Any]:
    raw = str(payload_json or "").strip()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _indexed_file_quality_score(file: IndexedFile) -> float:
    payload = _payload_dict(file.payload_json)
    raw_score = payload.get("quality_score", 0.0)
    try:
        return float(raw_score or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _write_building_state(conn: Any, task_id: str) -> None:
    now = _now_utc()
    await conn.execute(
        """
        INSERT INTO dedup_index_state (
            task_id, status, started_at, built_at, group_count, file_count, error_code, error_message
        ) VALUES (?, 'building', ?, NULL, 0, 0, '', '')
        ON CONFLICT(task_id) DO UPDATE SET
            status = 'building',
            started_at = excluded.started_at,
            built_at = NULL,
            group_count = 0,
            file_count = 0,
            error_code = '',
            error_message = ''
        """,
        (task_id, now),
    )


async def _write_ready_state(conn: Any, task_id: str, *, group_count: int, file_count: int) -> None:
    now = _now_utc()
    await conn.execute(
        """
        INSERT INTO dedup_index_state (
            task_id, status, started_at, built_at, group_count, file_count, error_code, error_message
        ) VALUES (?, 'ready', ?, ?, ?, ?, '', '')
        ON CONFLICT(task_id) DO UPDATE SET
            status = 'ready',
            started_at = COALESCE(dedup_index_state.started_at, excluded.started_at),
            built_at = excluded.built_at,
            group_count = excluded.group_count,
            file_count = excluded.file_count,
            error_code = '',
            error_message = ''
        """,
        (task_id, now, now, int(group_count), int(file_count)),
    )


async def _write_failed_state(conn: Any, task_id: str, *, error_code: str, error_message: str) -> None:
    now = _now_utc()
    code = str(error_code or "replace_failed")
    message = str(error_message or "")
    await conn.execute(
        """
        INSERT INTO dedup_index_state (
            task_id, status, started_at, built_at, group_count, file_count, error_code, error_message
        ) VALUES (?, 'failed', ?, NULL, 0, 0, ?, ?)
        ON CONFLICT(task_id) DO UPDATE SET
            status = 'failed',
            started_at = COALESCE(dedup_index_state.started_at, excluded.started_at),
            built_at = NULL,
            error_code = excluded.error_code,
            error_message = excluded.error_message
        """,
        (task_id, now, code, message),
    )


async def _write_stale_state(conn: Any, task_id: str) -> None:
    now = _now_utc()
    await conn.execute(
        """
        INSERT INTO dedup_index_state (
            task_id, status, started_at, built_at, group_count, file_count, error_code, error_message
        ) VALUES (?, 'stale', ?, NULL, 0, 0, '', '')
        ON CONFLICT(task_id) DO UPDATE SET
            status = 'stale',
            built_at = NULL,
            error_code = '',
            error_message = ''
        """,
        (task_id, now),
    )


async def _count_snapshot_rows(conn: Any, task_id: str) -> tuple[int, int]:
    group_cursor = await conn.execute("SELECT COUNT(*) AS count FROM dedup_result_groups WHERE task_id = ?", (task_id,))
    file_cursor = await conn.execute("SELECT COUNT(*) AS count FROM dedup_result_files WHERE task_id = ?", (task_id,))
    group_row = await group_cursor.fetchone()
    file_row = await file_cursor.fetchone()
    return int(group_row["count"] if hasattr(group_row, "keys") else group_row[0]), int(file_row["count"] if hasattr(file_row, "keys") else file_row[0])
