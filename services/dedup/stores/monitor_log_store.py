# -*- coding: utf-8 -*-
"""监控日志 SQLite 存储 (Batch 5 / H1c)

将 :class:`services.dedup.services.ingest_monitor.IngestMonitor` 的
``_logs`` 与 ``_known_files`` 状态从内存迁移到 SQLite, 让进程重启后:

- 历史 ``MonitorLog`` 记录不再丢失;
- ``known_files`` (media_id -> MediaFile) 仍能识别已经入库过的文件,
  避免把"已入库的旧文件"再次当作"新增文件"误报为重复。

设计与 :mod:`services.dedup.stores.operation_log` 保持一致:
- 每次调用都打开新的 ``aiosqlite.connect`` 并 close, 避免事件循环 affinity;
- ``_init_schema`` 在 ``_connection`` 内幂等执行, 老库平滑升级;
- 缺少 ``aiosqlite`` 依赖时直接抛 :class:`ConfigurationError`,
  让调用方明确感知降级而不是静默丢失数据 (与 ConfigStore 不同, 这里是关键持久化).
"""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, AsyncIterator, List, Optional

from core.data_paths import resolve_file_with_data_fallback
from core.db.aiosqlite_lifecycle import close_aiosqlite_connection
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger_adapter
from core.time_utils import parse_iso_datetime_utc

from ..models import MediaFile, MonitorLog

try:  # pragma: no cover - import guard
    import aiosqlite  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    aiosqlite = None  # type: ignore


logger = get_biz_logger_adapter(__name__)

# 默认数据库路径
DEFAULT_DB_PATH = "/data/dedup/monitor.db"


def _default_db_path() -> str:
    resolved, _used_fallback = resolve_file_with_data_fallback(DEFAULT_DB_PATH, fallback_name="dedup/monitor.db")
    return str(resolved)


# 默认日志保留天数 (与 operation_log 保持一致)
LOG_RETENTION_DAYS = 30


def _monitor_log_time_sort_key(timestamp: str) -> datetime:
    parsed = parse_iso_datetime_utc(timestamp)
    return parsed if parsed is not None else datetime.min


class MonitorLogStore:
    """监控日志 SQLite 存储

    提供 :class:`MonitorLog` 的 CRUD 与 :attr:`known_files` 的 KV 持久化。

    所有方法都是 ``async``; 同步上下文请通过 ``asyncio.run`` 调用。
    """

    def __init__(self, db_path: Optional[str] = None) -> None:
        """初始化监控日志存储

        Args:
            db_path: 数据库文件路径, 默认为 ``data/dedup/monitor.db``。
        """
        self._db_path = db_path or _default_db_path()

    def _ensure_db_dir(self) -> None:
        """确保数据库目录存在"""
        db_dir = os.path.dirname(self._db_path)
        if db_dir:
            Path(db_dir).mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[Any]:
        """每次调用打开新连接, 用完即关。

        与 :class:`OperationLogStore` 保持一致, 避免在不同 event loop 间复用连接
        引发 ``attached to a different loop`` 错误。
        """
        if aiosqlite is None:
            raise ConfigurationError("缺少依赖 aiosqlite：无法使用监控日志 SQLite 存储。请安装 requirements 中的 aiosqlite。")
        self._ensure_db_dir()
        conn = await aiosqlite.connect(self._db_path)
        try:
            conn.row_factory = aiosqlite.Row
            await self._init_schema(conn)
            yield conn
        finally:
            try:
                await close_aiosqlite_connection(conn)
            except Exception:
                logger.debug("Failed to close monitor log DB connection", exc_info=True)

    async def _init_schema(self, conn: Any) -> None:
        """初始化数据库表结构"""
        # monitor_logs: 一行一条 MonitorLog
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS monitor_logs (
                log_id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_name TEXT NOT NULL,
                media_id TEXT,
                duplicate_of TEXT,
                new_score REAL,
                existing_score REAL,
                action_taken TEXT,
                result TEXT NOT NULL
            )
            """
        )
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_monitor_logs_timestamp ON monitor_logs(timestamp DESC)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_monitor_logs_result ON monitor_logs(result)")

        # monitor_known_files: media_id -> JSON (MediaFile.to_dict)
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS monitor_known_files (
                media_id TEXT PRIMARY KEY,
                file_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        await conn.commit()

    # ------------------------------------------------------------------
    # MonitorLog CRUD
    # ------------------------------------------------------------------

    async def add_log(self, log: MonitorLog) -> None:
        """新增一条监控日志 (UPSERT 语义, 重复 log_id 则覆盖)。"""
        async with self._connection() as conn:
            await conn.execute(
                """
                INSERT INTO monitor_logs
                  (log_id, timestamp, file_path, file_name, media_id,
                   duplicate_of, new_score, existing_score, action_taken, result)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(log_id) DO UPDATE SET
                  timestamp = excluded.timestamp,
                  file_path = excluded.file_path,
                  file_name = excluded.file_name,
                  media_id = excluded.media_id,
                  duplicate_of = excluded.duplicate_of,
                  new_score = excluded.new_score,
                  existing_score = excluded.existing_score,
                  action_taken = excluded.action_taken,
                  result = excluded.result
                """,
                (
                    log.log_id,
                    log.timestamp,
                    log.file_path,
                    log.file_name,
                    log.media_id,
                    log.duplicate_of,
                    log.new_score,
                    log.existing_score,
                    log.action_taken,
                    log.result,
                ),
            )
            await conn.commit()

    async def update_log(self, log: MonitorLog) -> bool:
        """根据 log_id 更新现有记录, 不存在返回 False。"""
        async with self._connection() as conn:
            cursor = await conn.execute(
                """
                UPDATE monitor_logs
                SET timestamp = ?,
                    file_path = ?,
                    file_name = ?,
                    media_id = ?,
                    duplicate_of = ?,
                    new_score = ?,
                    existing_score = ?,
                    action_taken = ?,
                    result = ?
                WHERE log_id = ?
                """,
                (
                    log.timestamp,
                    log.file_path,
                    log.file_name,
                    log.media_id,
                    log.duplicate_of,
                    log.new_score,
                    log.existing_score,
                    log.action_taken,
                    log.result,
                    log.log_id,
                ),
            )
            await conn.commit()
            return cursor.rowcount > 0

    async def get_log(self, log_id: str) -> Optional[MonitorLog]:
        """根据 log_id 获取单条监控日志。"""
        async with self._connection() as conn:
            cursor = await conn.execute(
                "SELECT * FROM monitor_logs WHERE log_id = ?",
                (log_id,),
            )
            row = await cursor.fetchone()
            if row is None:
                return None
            return _row_to_log(row)

    async def list_logs(
        self,
        limit: int = 50,
        result_filter: Optional[List[str]] = None,
    ) -> List[MonitorLog]:
        """按时间倒序获取监控日志列表。

        Args:
            limit: 最多返回的记录数 (1..N)
            result_filter: 仅保留 ``result`` 在该列表中的记录;
                ``None`` 表示不过滤。
        """
        async with self._connection() as conn:
            params: List[Any] = []
            sql = "SELECT * FROM monitor_logs"
            if result_filter:
                placeholders = ",".join(["?"] * len(result_filter))
                sql += f" WHERE result IN ({placeholders})"
                params.extend(result_filter)
            sql += " ORDER BY timestamp DESC"
            cursor = await conn.execute(sql, params)
            rows = await cursor.fetchall()
            logs = [_row_to_log(row) for row in rows]
            logs.sort(key=lambda log: _monitor_log_time_sort_key(log.timestamp), reverse=True)
            return logs[: int(max(0, limit))]

    async def clear_logs(self) -> int:
        """清空所有监控日志, 返回删除条数。"""
        async with self._connection() as conn:
            cursor = await conn.execute("DELETE FROM monitor_logs")
            await conn.commit()
            return cursor.rowcount

    async def prune_old(self, days: int = LOG_RETENTION_DAYS) -> int:
        """删除 ``timestamp`` 早于 ``days`` 天前的日志, 返回删除条数。

        ``timestamp`` 可能来自历史导入数据并携带不同 ISO offset; 清理时必须
        先规范到 UTC, 不能直接比较原始字符串。
        """
        cutoff_dt = (datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=int(days))).replace(tzinfo=None)
        async with self._connection() as conn:
            cursor = await conn.execute("SELECT log_id, timestamp FROM monitor_logs")
            rows = await cursor.fetchall()
            stale_ids = [str(row["log_id"]) for row in rows if (parsed := parse_iso_datetime_utc(row["timestamp"])) is not None and parsed < cutoff_dt]
            if not stale_ids:
                return 0
            placeholders = ",".join(["?"] * len(stale_ids))
            cursor = await conn.execute(f"DELETE FROM monitor_logs WHERE log_id IN ({placeholders})", stale_ids)
            await conn.commit()
            return cursor.rowcount

    # ------------------------------------------------------------------
    # known_files (media_id -> MediaFile) KV
    # ------------------------------------------------------------------

    async def set_known_file(self, file: MediaFile) -> None:
        """记录 / 更新 known_files。``file.media_id`` 为空则忽略。"""
        if not file.media_id:
            return
        now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        async with self._connection() as conn:
            await conn.execute(
                """
                INSERT INTO monitor_known_files (media_id, file_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(media_id) DO UPDATE SET
                    file_json = excluded.file_json,
                    updated_at = excluded.updated_at
                """,
                (file.media_id, json.dumps(file.to_dict(), ensure_ascii=False), now),
            )
            await conn.commit()

    async def get_known_file(self, media_id: str) -> Optional[MediaFile]:
        """获取已知文件; 不存在返回 None。"""
        async with self._connection() as conn:
            cursor = await conn.execute(
                "SELECT file_json FROM monitor_known_files WHERE media_id = ?",
                (media_id,),
            )
            row = await cursor.fetchone()
            if row is None:
                return None
            try:
                return MediaFile.from_dict(json.loads(row["file_json"]))
            except Exception:
                logger.warn(
                    "⚠️ monitor_known_files 反序列化失败：将该 media_id 视为未知。建议清理或重新入库。",
                    media_id=media_id,
                    exc_info=True,
                )
                return None

    async def list_known_files(self) -> List[MediaFile]:
        """加载全部 known_files (用于进程启动时把内存缓存暖热)。"""
        async with self._connection() as conn:
            cursor = await conn.execute("SELECT file_json FROM monitor_known_files")
            rows = await cursor.fetchall()
        result: List[MediaFile] = []
        for row in rows:
            try:
                result.append(MediaFile.from_dict(json.loads(row["file_json"])))
            except Exception:
                logger.warn(
                    "⚠️ monitor_known_files 反序列化失败：跳过该条记录。建议清理对应行。",
                    exc_info=True,
                )
        return result

    async def clear_known_files(self) -> int:
        """清空 known_files, 返回删除条数。"""
        async with self._connection() as conn:
            cursor = await conn.execute("DELETE FROM monitor_known_files")
            await conn.commit()
            return cursor.rowcount


# ----------------------------------------------------------------------
# 反序列化辅助
# ----------------------------------------------------------------------


def _row_to_log(row: Any) -> MonitorLog:
    """SQLite Row -> MonitorLog dataclass。"""
    return MonitorLog(
        log_id=row["log_id"],
        timestamp=row["timestamp"],
        file_path=row["file_path"],
        file_name=row["file_name"],
        media_id=row["media_id"],
        duplicate_of=row["duplicate_of"],
        new_score=row["new_score"],
        existing_score=row["existing_score"],
        action_taken=row["action_taken"],
        result=row["result"],
    )


# ----------------------------------------------------------------------
# 单例
# ----------------------------------------------------------------------

_monitor_log_store: Optional[MonitorLogStore] = None


def get_monitor_log_store() -> MonitorLogStore:
    """获取全局 :class:`MonitorLogStore` 单例。"""
    global _monitor_log_store
    if _monitor_log_store is None:
        _monitor_log_store = MonitorLogStore()
    return _monitor_log_store


def reset_monitor_log_store() -> None:
    """重置单例 (仅用于测试)。"""
    global _monitor_log_store
    _monitor_log_store = None


__all__ = [
    "DEFAULT_DB_PATH",
    "LOG_RETENTION_DAYS",
    "MonitorLogStore",
    "get_monitor_log_store",
    "reset_monitor_log_store",
]
