from __future__ import annotations

import asyncio
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from core.data_paths import resolve_file_with_data_fallback
from core.db.pool_config import PoolConfig
from core.db.pool_manager import get_sync_pool, remove_sync_pool
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

_REPLAY_PENDING = "pending"
_REPLAY_SENT = "sent"
_REPLAY_FAILED = "failed"
_REPLAY_INFLIGHT = "inflight"
_REPLAY_VALID = {_REPLAY_PENDING, _REPLAY_SENT, _REPLAY_FAILED, _REPLAY_INFLIGHT}
_BOOL_TRUE = {"1", "true", "yes", "on"}
_BOOL_FALSE = {"0", "false", "no", "off", ""}


def _settings_bool(settings: Any, attr: str, default: bool = False) -> bool:
    try:
        value = getattr(settings, attr, default)
    except (AttributeError, TypeError):
        return default
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    raw = str(value).strip().lower()
    if raw in _BOOL_TRUE:
        return True
    if raw in _BOOL_FALSE:
        return False
    return bool(value)


class SQLiteWebhookOutboxShadow:
    """Best-effort webhook ingress shadow writer.

    Purpose:
    - Record ingress events to SQLite as "shadow outbox" during migration.
    - Never block or fail the primary webhook ingestion path.
    """

    def __init__(self, *, settings: Any, db_connect_timeout: float = 30.0) -> None:
        self.enabled = _settings_bool(settings, "WEBHOOK_OUTBOX_SHADOW_ENABLED", True)
        configured = str(getattr(settings, "WEBHOOK_OUTBOX_DB_PATH", "") or "").strip()
        if not configured:
            configured = str(getattr(settings, "TG_BOT_DB_PATH", "") or "").strip() or "/data/tg_bot.db"

        fallback_name = Path(configured).name or "tg_bot.db"
        resolved, used_fallback = resolve_file_with_data_fallback(configured, fallback_name=fallback_name)
        self._db_path = str(resolved)
        self._max_payload_bytes = int(getattr(settings, "WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES", 128 * 1024) or (128 * 1024))
        self._max_payload_bytes = max(1024, min(2 * 1024 * 1024, self._max_payload_bytes))
        self._db_connect_timeout = float(db_connect_timeout)
        self._schema_ready = False
        self._schema_lock = threading.Lock()

        if used_fallback:
            biz.warn_once(
                "⚠️ Webhook outbox shadow 路径不可写：已自动回退到可写目录。",
                key=f"webhook_outbox_shadow_path_fallback:{configured}",
                count_repeats=False,
                原路径=str(configured),
                备用路径=self._db_path,
                建议="如需固定路径，请将 WEBHOOK_OUTBOX_DB_PATH 配置到可写目录。",
            )

    @property
    def db_path(self) -> str:
        return self._db_path

    def close(self) -> None:
        try:
            remove_sync_pool(self._db_path, close=True, timeout=5.0)
        except Exception as e:
            biz.warn_once(
                "⚠️ Webhook outbox shadow 关闭连接池失败（已忽略）。建议检查数据库连接池状态。",
                key=f"webhook_outbox_shadow_close:{self._db_path}",
                错误类型=type(e).__name__,
            )

    def _pool(self) -> Any:
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        config = PoolConfig(
            min_size=0,
            max_size=4,
            max_idle_time=300.0,
            connection_timeout=self._db_connect_timeout,
        )
        return get_sync_pool(self._db_path, config)

    def _ensure_schema(self, conn: Any) -> None:
        if self._schema_ready:
            return
        with self._schema_lock:
            if self._schema_ready:
                return
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS webhook_outbox_shadow (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    created_ts INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    trace_id TEXT,
                    event_name TEXT,
                    dedup_key TEXT,
                    item_id TEXT,
                    item_name TEXT,
                    ingest_status TEXT NOT NULL,
                    enqueue_ok INTEGER NOT NULL DEFAULT 0,
                    reason TEXT,
                    payload_json TEXT,
                    payload_bytes INTEGER NOT NULL DEFAULT 0,
                    replay_status TEXT NOT NULL DEFAULT 'pending',
                    replay_attempts INTEGER NOT NULL DEFAULT 0,
                    replay_last_error TEXT,
                    replay_updated_at TEXT,
                    replay_processed_at TEXT
                );
                """
            )
            self._ensure_legacy_columns(conn)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_webhook_outbox_shadow_created_ts ON webhook_outbox_shadow(created_ts DESC);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_webhook_outbox_shadow_dedup_key ON webhook_outbox_shadow(dedup_key);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_webhook_outbox_shadow_status ON webhook_outbox_shadow(ingest_status, created_ts DESC);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_webhook_outbox_shadow_replay_status ON webhook_outbox_shadow(replay_status, created_ts DESC);")
            self._schema_ready = True

    def _table_columns(self, conn: Any) -> set[str]:
        try:
            rows = conn.execute("PRAGMA table_info(webhook_outbox_shadow)").fetchall() or []
            cols: set[str] = set()
            for r in rows:
                try:
                    if len(r) >= 2:
                        cols.add(str(r[1]))
                except Exception:
                    continue
            return cols
        except Exception:
            return set()

    def _ensure_legacy_columns(self, conn: Any) -> None:
        cols = self._table_columns(conn)

        def _add(col: str, ddl: str) -> None:
            if col in cols:
                return
            conn.execute(f"ALTER TABLE webhook_outbox_shadow ADD COLUMN {ddl};")
            cols.add(col)

        _add("replay_status", "replay_status TEXT NOT NULL DEFAULT 'pending'")
        _add("replay_attempts", "replay_attempts INTEGER NOT NULL DEFAULT 0")
        _add("replay_last_error", "replay_last_error TEXT")
        _add("replay_updated_at", "replay_updated_at TEXT")
        _add("replay_processed_at", "replay_processed_at TEXT")

        # Backfill updated_at and normalize status for rows from old schema.
        conn.execute(
            """
            UPDATE webhook_outbox_shadow
            SET replay_updated_at = COALESCE(NULLIF(replay_updated_at, ''), created_at)
            WHERE replay_updated_at IS NULL OR replay_updated_at = '';
            """
        )
        conn.execute(
            """
            UPDATE webhook_outbox_shadow
            SET replay_status = CASE
                WHEN UPPER(COALESCE(ingest_status, '')) IN ('ACCEPTED', 'DUPLICATE') THEN 'sent'
                WHEN UPPER(COALESCE(ingest_status, '')) IN ('QUEUE_FULL', 'STOPPED', 'ERROR') THEN 'pending'
                ELSE 'pending'
            END
            WHERE replay_status IS NULL OR replay_status = '' OR replay_status NOT IN ('pending', 'sent', 'failed', 'inflight');
            """
        )
        conn.execute(
            """
            UPDATE webhook_outbox_shadow
            SET replay_status = 'sent',
                replay_processed_at = COALESCE(NULLIF(replay_processed_at, ''), created_at)
            WHERE replay_status = 'pending'
              AND UPPER(COALESCE(ingest_status, '')) IN ('ACCEPTED', 'DUPLICATE');
            """
        )

    def _derive_replay_status(self, ingest_status: str, enqueue_ok: bool) -> str:
        s = str(ingest_status or "").strip().upper()
        if bool(enqueue_ok) and s == "ACCEPTED":
            return _REPLAY_SENT
        if s == "DUPLICATE":
            return _REPLAY_SENT
        if s in {"QUEUE_FULL", "STOPPED", "ERROR"}:
            return _REPLAY_PENDING
        return _REPLAY_PENDING

    def _normalize_statuses(self, statuses: Iterable[str]) -> list[str]:
        out: list[str] = []
        for s in statuses:
            v = str(s or "").strip().lower()
            if v in _REPLAY_VALID:
                out.append(v)
        return out or [_REPLAY_PENDING]

    def _rows_to_dicts(self, rows: Iterable[Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "id": int(r[0]),
                    "created_at": str(r[1] or ""),
                    "source": str(r[2] or ""),
                    "trace_id": str(r[3] or ""),
                    "event_name": str(r[4] or ""),
                    "dedup_key": str(r[5] or ""),
                    "item_id": str(r[6] or ""),
                    "item_name": str(r[7] or ""),
                    "ingest_status": str(r[8] or ""),
                    "enqueue_ok": bool(int(r[9] or 0)),
                    "reason": str(r[10] or ""),
                    "payload_json": str(r[11] or ""),
                    "payload_bytes": int(r[12] or 0),
                    "replay_status": str(r[13] or ""),
                    "replay_attempts": int(r[14] or 0),
                    "replay_last_error": str(r[15] or ""),
                    "replay_updated_at": str(r[16] or ""),
                    "replay_processed_at": str(r[17] or ""),
                }
            )
        return out

    def _serialize_payload(self, payload: Any) -> tuple[str, int]:
        raw = json.dumps(payload, ensure_ascii=False, default=str)
        raw_bytes = len(raw.encode("utf-8", errors="ignore"))
        if raw_bytes <= self._max_payload_bytes:
            return raw, raw_bytes

        preview = raw[:2048]
        truncated = json.dumps(
            {
                "_truncated": True,
                "payload_bytes": raw_bytes,
                "max_payload_bytes": self._max_payload_bytes,
                "preview": preview,
            },
            ensure_ascii=False,
        )
        return truncated, raw_bytes

    def record_ingest(
        self,
        *,
        payload: Any,
        dedup_key: str,
        item_id: str,
        item_name: str,
        ingest_status: str,
        enqueue_ok: bool,
        reason: str = "",
        trace_id: str = "",
        source: str = "emby",
        event_name: str = "",
    ) -> bool:
        if not self.enabled:
            return False

        try:
            payload_json, payload_bytes = self._serialize_payload(payload)
            now = datetime.now(timezone.utc)
            created_at = now.isoformat()
            created_ts = int(time.time())
            replay_status = self._derive_replay_status(str(ingest_status or ""), bool(enqueue_ok))
            replay_updated_at = created_at
            replay_processed_at = created_at if replay_status == _REPLAY_SENT else None

            pool = self._pool()
            with pool.connection() as conn:
                self._ensure_schema(conn)
                conn.execute(
                    """
                    INSERT INTO webhook_outbox_shadow (
                        created_at, created_ts, source, trace_id, event_name, dedup_key,
                        item_id, item_name, ingest_status, enqueue_ok, reason, payload_json, payload_bytes,
                        replay_status, replay_attempts, replay_last_error, replay_updated_at, replay_processed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        created_at,
                        created_ts,
                        str(source or "emby"),
                        str(trace_id or ""),
                        str(event_name or ""),
                        str(dedup_key or ""),
                        str(item_id or ""),
                        str(item_name or ""),
                        str(ingest_status or ""),
                        1 if bool(enqueue_ok) else 0,
                        str(reason or ""),
                        payload_json,
                        int(payload_bytes),
                        replay_status,
                        0,
                        "",
                        replay_updated_at,
                        replay_processed_at,
                    ),
                )
            return True
        except Exception as e:
            biz.warn_once(
                "⚠️ Webhook outbox shadow 写入失败（已忽略，主流程继续）。建议检查数据库路径/权限。",
                key=f"webhook_outbox_shadow_write:{self._db_path}",
                错误类型=type(e).__name__,
            )
            return False

    async def record_ingest_async(self, **kwargs: Any) -> bool:
        if not self.enabled:
            return False
        return await asyncio.to_thread(self.record_ingest, **kwargs)

    def list_for_replay(
        self,
        *,
        limit: int = 50,
        statuses: Iterable[str] = (_REPLAY_PENDING, _REPLAY_FAILED),
    ) -> list[dict[str, Any]]:
        if not self.enabled:
            return []
        limit_val = max(1, min(int(limit or 1), 1000))
        wanted = self._normalize_statuses(statuses)
        marks = ",".join("?" for _ in wanted)
        sql = f"""
            SELECT id, created_at, source, trace_id, event_name, dedup_key,
                   item_id, item_name, ingest_status, enqueue_ok, reason,
                   payload_json, payload_bytes, replay_status, replay_attempts,
                   replay_last_error, replay_updated_at, replay_processed_at
            FROM webhook_outbox_shadow
            WHERE replay_status IN ({marks})
            ORDER BY id ASC
            LIMIT ?
        """

        try:
            pool = self._pool()
            with pool.connection() as conn:
                self._ensure_schema(conn)
                rows = conn.execute(sql, (*wanted, limit_val)).fetchall() or []
            return self._rows_to_dicts(rows)
        except Exception as e:
            biz.warn_once(
                "⚠️ Webhook outbox shadow 查询失败（已忽略）。建议检查数据库路径/权限。",
                key=f"webhook_outbox_shadow_list:{self._db_path}",
                错误类型=type(e).__name__,
            )
            return []

    def claim_for_replay(
        self,
        *,
        limit: int = 50,
        statuses: Iterable[str] = (_REPLAY_PENDING, _REPLAY_FAILED),
        max_attempts: int = 0,
    ) -> list[dict[str, Any]]:
        if not self.enabled:
            return []
        limit_val = max(1, min(int(limit or 1), 1000))
        max_attempts_val = max(0, int(max_attempts or 0))
        wanted_all = self._normalize_statuses(statuses)
        wanted = [s for s in wanted_all if s in {_REPLAY_PENDING, _REPLAY_FAILED}]
        if not wanted:
            wanted = [_REPLAY_PENDING, _REPLAY_FAILED]

        select_marks = ",".join("?" for _ in wanted)
        select_where = [f"replay_status IN ({select_marks})"]
        select_args: list[Any] = [*wanted]
        if max_attempts_val > 0:
            select_where.append("COALESCE(replay_attempts, 0) < ?")
            select_args.append(max_attempts_val)
        select_sql = f"""
            SELECT id
            FROM webhook_outbox_shadow
            WHERE {" AND ".join(select_where)}
            ORDER BY id ASC
            LIMIT ?
        """
        select_args.append(limit_val)

        try:
            pool = self._pool()
            with pool.connection() as conn:
                self._ensure_schema(conn)
                conn.execute("BEGIN IMMEDIATE;")
                try:
                    id_rows = conn.execute(select_sql, tuple(select_args)).fetchall() or []
                    ids = [int(r[0]) for r in id_rows if r and int(r[0] or 0) > 0]
                    if not ids:
                        conn.execute("COMMIT;")
                        return []

                    id_marks = ",".join("?" for _ in ids)
                    now = datetime.now(timezone.utc).isoformat()
                    status_marks = ",".join("?" for _ in wanted)
                    conn.execute(
                        f"""
                        UPDATE webhook_outbox_shadow
                        SET replay_status = ?,
                            replay_updated_at = ?
                        WHERE id IN ({id_marks})
                          AND replay_status IN ({status_marks})
                        """,
                        (
                            _REPLAY_INFLIGHT,
                            now,
                            *ids,
                            *wanted,
                        ),
                    )
                    rows = (
                        conn.execute(
                            f"""
                        SELECT id, created_at, source, trace_id, event_name, dedup_key,
                               item_id, item_name, ingest_status, enqueue_ok, reason,
                               payload_json, payload_bytes, replay_status, replay_attempts,
                               replay_last_error, replay_updated_at, replay_processed_at
                        FROM webhook_outbox_shadow
                        WHERE id IN ({id_marks})
                          AND replay_status = ?
                        ORDER BY id ASC
                        """,
                            (
                                *ids,
                                _REPLAY_INFLIGHT,
                            ),
                        ).fetchall()
                        or []
                    )
                    conn.execute("COMMIT;")
                    return self._rows_to_dicts(rows)
                except Exception:
                    try:
                        conn.execute("ROLLBACK;")
                    except Exception as exc:
                        biz.warn_once(
                            "⚠️ Webhook outbox shadow：事务回滚失败，已忽略（不影响主异常抛出）。建议：检查 SQLite 连接状态/事务一致性。",
                            exc=exc,
                        )
                    raise
        except Exception as e:
            biz.warn_once(
                "⚠️ Webhook outbox shadow 领取失败（已忽略）。建议检查数据库路径/权限。",
                key=f"webhook_outbox_shadow_claim:{self._db_path}",
                错误类型=type(e).__name__,
            )
            return []

    async def claim_for_replay_async(
        self,
        *,
        limit: int = 50,
        statuses: Iterable[str] = (_REPLAY_PENDING, _REPLAY_FAILED),
        max_attempts: int = 0,
    ) -> list[dict[str, Any]]:
        return await asyncio.to_thread(
            self.claim_for_replay,
            limit=limit,
            statuses=statuses,
            max_attempts=max_attempts,
        )

    def _collect_stale_inflight_ids(
        self,
        *,
        conn: Any,
        older_than_seconds: int,
        max_rows: int | None = None,
    ) -> list[int]:
        threshold_s = max(1, int(older_than_seconds or 1))
        limit_rows: int | None = None
        if max_rows is not None:
            limit_rows = max(1, min(int(max_rows or 1), 5000))
        now_dt = datetime.now(timezone.utc)
        stale_ids: list[int] = []
        cursor = conn.execute(
            """
            SELECT id, replay_updated_at
            FROM webhook_outbox_shadow
            WHERE replay_status = ?
            ORDER BY id ASC
            """,
            (_REPLAY_INFLIGHT,),
        )

        for rid, updated_at in cursor:
            row_id = int(rid or 0)
            if row_id <= 0:
                continue
            raw = str(updated_at or "").strip()
            stale_hit = False
            if not raw:
                stale_hit = True
            else:
                try:
                    dt = datetime.fromisoformat(raw)
                except Exception:
                    stale_hit = True
                else:
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    age_s = max(0, int((now_dt - dt).total_seconds()))
                    if age_s >= threshold_s:
                        stale_hit = True

            if stale_hit:
                stale_ids.append(row_id)
                if limit_rows is not None and len(stale_ids) >= limit_rows:
                    break
        return stale_ids

    def requeue_stale_inflight(
        self,
        *,
        older_than_seconds: int = 300,
        to_status: str = _REPLAY_FAILED,
        reason: str = "inflight_stale_requeued",
        max_rows: int = 200,
    ) -> int:
        if not self.enabled:
            return 0
        target = str(to_status or _REPLAY_FAILED).strip().lower()
        if target not in {_REPLAY_PENDING, _REPLAY_FAILED}:
            target = _REPLAY_FAILED
        err_text = str(reason or "inflight_stale_requeued")[:1000]

        now_iso = datetime.now(timezone.utc).isoformat()

        try:
            pool = self._pool()
            with pool.connection() as conn:
                self._ensure_schema(conn)
                stale_ids = self._collect_stale_inflight_ids(
                    conn=conn,
                    older_than_seconds=older_than_seconds,
                    max_rows=max_rows,
                )
                if not stale_ids:
                    return 0

                marks = ",".join("?" for _ in stale_ids)
                processed_at = now_iso if target == _REPLAY_FAILED else ""
                last_error = err_text if target == _REPLAY_FAILED else ""
                cur = conn.execute(
                    f"""
                    UPDATE webhook_outbox_shadow
                    SET replay_status = ?,
                        replay_last_error = ?,
                        replay_updated_at = ?,
                        replay_processed_at = ?
                    WHERE id IN ({marks})
                      AND replay_status = ?
                    """,
                    (
                        target,
                        last_error,
                        now_iso,
                        processed_at,
                        *stale_ids,
                        _REPLAY_INFLIGHT,
                    ),
                )
                return int(getattr(cur, "rowcount", 0) or 0)
        except Exception as e:
            biz.warn_once(
                "⚠️ Webhook outbox shadow 回收 inflight 失败（已忽略）。建议检查数据库路径/权限。",
                key=f"webhook_outbox_shadow_requeue_inflight:{self._db_path}",
                错误类型=type(e).__name__,
            )
            return 0

    def count_stale_inflight(self, *, older_than_seconds: int = 300) -> int:
        if not self.enabled:
            return 0
        try:
            pool = self._pool()
            with pool.connection() as conn:
                self._ensure_schema(conn)
                stale_ids = self._collect_stale_inflight_ids(
                    conn=conn,
                    older_than_seconds=older_than_seconds,
                    max_rows=None,
                )
                return len(stale_ids)
        except Exception as e:
            biz.warn_once(
                "⚠️ Webhook outbox shadow 统计 inflight 失败（已忽略）。建议检查数据库路径/权限。",
                key=f"webhook_outbox_shadow_count_stale_inflight:{self._db_path}",
                错误类型=type(e).__name__,
            )
            return 0

    async def requeue_stale_inflight_async(
        self,
        *,
        older_than_seconds: int = 300,
        to_status: str = _REPLAY_FAILED,
        reason: str = "inflight_stale_requeued",
        max_rows: int = 200,
    ) -> int:
        return await asyncio.to_thread(
            self.requeue_stale_inflight,
            older_than_seconds=older_than_seconds,
            to_status=to_status,
            reason=reason,
            max_rows=max_rows,
        )

    async def count_stale_inflight_async(self, *, older_than_seconds: int = 300) -> int:
        return await asyncio.to_thread(self.count_stale_inflight, older_than_seconds=older_than_seconds)

    async def list_for_replay_async(
        self,
        *,
        limit: int = 50,
        statuses: Iterable[str] = (_REPLAY_PENDING, _REPLAY_FAILED),
    ) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self.list_for_replay, limit=limit, statuses=statuses)

    def mark_replay_result(self, *, row_id: int, sent: bool, error: str = "") -> bool:
        if not self.enabled:
            return False
        rid = int(row_id or 0)
        if rid <= 0:
            return False

        status = _REPLAY_SENT if bool(sent) else _REPLAY_FAILED
        now = datetime.now(timezone.utc).isoformat()
        err = "" if sent else str(error or "")[:1000]

        try:
            pool = self._pool()
            with pool.connection() as conn:
                self._ensure_schema(conn)
                cur = conn.execute(
                    """
                    UPDATE webhook_outbox_shadow
                    SET replay_status = ?,
                        replay_attempts = COALESCE(replay_attempts, 0) + 1,
                        replay_last_error = ?,
                        replay_updated_at = ?,
                        replay_processed_at = ?
                    WHERE id = ?
                    """,
                    (
                        status,
                        err,
                        now,
                        now,
                        rid,
                    ),
                )
            return int(getattr(cur, "rowcount", 0) or 0) >= 1
        except Exception as e:
            biz.warn_once(
                "⚠️ Webhook outbox shadow 状态更新失败（已忽略）。建议检查数据库路径/权限。",
                key=f"webhook_outbox_shadow_mark:{self._db_path}",
                错误类型=type(e).__name__,
            )
            return False

    async def mark_replay_result_async(self, *, row_id: int, sent: bool, error: str = "") -> bool:
        return await asyncio.to_thread(self.mark_replay_result, row_id=row_id, sent=sent, error=error)

    def summarize(self) -> dict[str, Any]:
        if not self.enabled:
            return {"enabled": False, "total": 0, "by_replay_status": {}, "by_ingest_status": {}}
        try:
            pool = self._pool()
            with pool.connection() as conn:
                self._ensure_schema(conn)
                total_row = conn.execute("SELECT COUNT(1) FROM webhook_outbox_shadow").fetchone()
                replay_rows = conn.execute(
                    "SELECT replay_status, COUNT(1) FROM webhook_outbox_shadow GROUP BY replay_status ORDER BY replay_status ASC"
                ).fetchall()
                ingest_rows = conn.execute(
                    "SELECT ingest_status, COUNT(1) FROM webhook_outbox_shadow GROUP BY ingest_status ORDER BY ingest_status ASC"
                ).fetchall()

            by_replay: dict[str, int] = {}
            by_ingest: dict[str, int] = {}
            for k, v in replay_rows or []:
                by_replay[str(k or "")] = int(v or 0)
            for k, v in ingest_rows or []:
                by_ingest[str(k or "")] = int(v or 0)

            return {
                "enabled": True,
                "total": int((total_row or [0])[0] or 0),
                "by_replay_status": by_replay,
                "by_ingest_status": by_ingest,
            }
        except Exception as e:
            biz.warn_once(
                "⚠️ Webhook outbox shadow 汇总失败（已忽略）。建议检查数据库路径/权限。",
                key=f"webhook_outbox_shadow_summary:{self._db_path}",
                错误类型=type(e).__name__,
            )
            return {"enabled": True, "total": 0, "by_replay_status": {}, "by_ingest_status": {}}

    async def summarize_async(self) -> dict[str, Any]:
        return await asyncio.to_thread(self.summarize)


__all__ = ["SQLiteWebhookOutboxShadow"]
