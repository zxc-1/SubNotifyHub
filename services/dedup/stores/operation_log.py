"""操作日志存储服务

使用 SQLite 存储操作日志，支持：
- 记录所有清理操作
- 查询操作日志（分页、按时间筛选）
- 撤销操作（仅支持 move/trash）
- 自动清理旧日志（30天）
"""

from __future__ import annotations

import json
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, List, Optional, Tuple

# NOTE:
# This store is exercised heavily by property-based tests that run async calls
# using fresh event loops (see tests/property/test_operation_log.py::run_async).
# Caching an asyncio.Lock / aiosqlite connection / async pool across event loops
# causes "attached to a different loop" errors and flaky failures.
#
# To keep behavior deterministic (and still correct), we open a fresh aiosqlite
# connection per operation and close it immediately. This avoids loop affinity
# issues and eliminates global async-pool growth during tests.
#
# If you later want pooling in production, wrap this store behind a service
# layer that owns a single long-lived event loop.
from core.data_paths import resolve_file_with_data_fallback
from core.db.aiosqlite_lifecycle import close_aiosqlite_connection
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger_adapter
from core.time_utils import parse_iso_datetime_utc

from ..models import OperationFile, OperationLogEntry, UndoResult

try:
    import aiosqlite  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    aiosqlite = None  # type: ignore


logger = get_biz_logger_adapter(__name__)

# 默认数据库路径
DEFAULT_DB_PATH = "/data/dedup/operations.db"


def _default_db_path() -> str:
    resolved, _used_fallback = resolve_file_with_data_fallback(DEFAULT_DB_PATH, fallback_name="dedup/operations.db")
    return str(resolved)


# 日志保留天数
LOG_RETENTION_DAYS = 30


def _operation_time_sort_key(value: str) -> datetime:
    parsed = parse_iso_datetime_utc(value)
    return parsed if parsed is not None else datetime.min


class OperationLogStore:
    """操作日志存储

    使用 SQLite 存储操作日志，支持记录、查询、撤销和自动清理。
    """

    def __init__(
        self,
        db_path: Optional[str] = None,
        cloud115_ops: Optional[Any] = None,
    ) -> None:
        """初始化操作日志存储

        Args:
            db_path: 数据库文件路径，默认为 data/dedup_operations.db
            cloud115_ops: 115 网盘文件操作客户端（用于撤销操作）
        """
        self._db_path = db_path or _default_db_path()
        self._cloud115_ops = cloud115_ops
        # Keep no loop-bound state here (see NOTE above).

    def _ensure_db_dir(self) -> None:
        """确保数据库目录存在"""
        db_dir = os.path.dirname(self._db_path)
        if db_dir:
            Path(db_dir).mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def _connection(self) -> Any:
        """Yield a fresh aiosqlite connection and close it afterwards.

        This is intentionally *not* pooled to avoid event-loop affinity issues
        in tests where each async call runs under a different loop.
        """
        if aiosqlite is None:
            raise ConfigurationError("缺少依赖 aiosqlite：无法使用异步 dedup 存储。请安装 requirements 中的 aiosqlite。")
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
                logger.debug("Failed to close operation log DB connection", exc_info=True)

    async def _init_schema(self, conn: Any) -> None:
        """初始化数据库表结构"""
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS operation_logs (
                op_id TEXT PRIMARY KEY,
                op_type TEXT NOT NULL,
                files_json TEXT NOT NULL,
                total_size INTEGER NOT NULL,
                file_count INTEGER NOT NULL,
                status TEXT NOT NULL,
                can_undo INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                undone_at TEXT,
                error_message TEXT
            )
        """
        )

        # 创建索引
        await conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_created_at ON operation_logs(created_at)
        """
        )
        await conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_op_type ON operation_logs(op_type)
        """
        )

        await conn.commit()

    async def log_operation(
        self,
        op_type: str,
        files: List[OperationFile],
        status: str = "success",
        error_message: str = "",
    ) -> OperationLogEntry:
        """记录操作日志

        Args:
            op_type: 操作类型 (move/trash/delete)
            files: 涉及的文件列表
            status: 操作状态 (success/partial/failed)
            error_message: 错误信息

        Returns:
            创建的日志条目
        """
        async with self._connection() as conn:
            entry = OperationLogEntry(
                op_id=str(uuid.uuid4()),
                op_type=op_type,
                files=files,
                status=status,
                error_message=error_message,
            )

            files_json = json.dumps([f.to_dict() for f in files], ensure_ascii=False)

            await conn.execute(
                """
                INSERT INTO operation_logs
                (op_id, op_type, files_json, total_size, file_count, status,
                 can_undo, created_at, undone_at, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.op_id,
                    entry.op_type,
                    files_json,
                    entry.total_size,
                    entry.file_count,
                    entry.status,
                    1 if entry.can_undo else 0,
                    entry.created_at,
                    entry.undone_at or None,  # 空字符串转为 NULL
                    entry.error_message or None,  # 空字符串转为 NULL
                ),
            )
            await conn.commit()

            logger.detail(
                "记录操作日志 - ID=%s 类型=%s 文件数=%d",
                entry.op_id,
                entry.op_type,
                entry.file_count,
            )

            return entry

    async def get_logs(
        self,
        page: int = 1,
        page_size: int = 20,
        op_type: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> Tuple[List[OperationLogEntry], int]:
        """查询操作日志

        Args:
            page: 页码（从 1 开始）
            page_size: 每页数量
            op_type: 操作类型筛选
            start_date: 开始日期 (ISO 格式)
            end_date: 结束日期 (ISO 格式)

        Returns:
            (日志列表, 总数)
        """
        async with self._connection() as conn:
            # 仅保留稳定的 SQL 过滤；时间过滤改在 Python 层按 UTC 归一化比较，
            # 避免不同 ISO offset 字符串在 SQL 字典序下出现真实时间误判。
            conditions = []
            params = []

            if op_type:
                conditions.append("op_type = ?")
                params.append(op_type)

            where_clause = ""
            if conditions:
                where_clause = "WHERE " + " AND ".join(conditions)

            start_dt = parse_iso_datetime_utc(start_date) if start_date else None
            end_dt = parse_iso_datetime_utc(end_date) if end_date else None

            offset = (page - 1) * page_size
            data_sql = f"""
                SELECT * FROM operation_logs
                {where_clause}
            """
            cursor = await conn.execute(data_sql, params)
            rows = await cursor.fetchall()

            entries = []
            for row in rows:
                files = [OperationFile.from_dict(f) for f in json.loads(row["files_json"])]
                entry = OperationLogEntry(
                    op_id=row["op_id"],
                    op_type=row["op_type"],
                    files=files,
                    total_size=row["total_size"],
                    file_count=row["file_count"],
                    status=row["status"],
                    can_undo=bool(row["can_undo"]),
                    created_at=row["created_at"],
                    undone_at=row["undone_at"] or "",
                    error_message=row["error_message"] or "",
                )
                created_at_dt = _operation_time_sort_key(entry.created_at)
                if start_dt is not None and created_at_dt < start_dt:
                    continue
                if end_dt is not None and created_at_dt > end_dt:
                    continue
                entries.append(entry)

            total = len(entries)
            entries.sort(key=lambda entry: (_operation_time_sort_key(entry.created_at), entry.op_id), reverse=True)
            return entries[offset : offset + page_size], total

    async def get_log(self, op_id: str) -> Optional[OperationLogEntry]:
        """获取单条操作日志

        Args:
            op_id: 操作 ID

        Returns:
            日志条目，不存在则返回 None
        """
        async with self._connection() as conn:
            cursor = await conn.execute(
                "SELECT * FROM operation_logs WHERE op_id = ?",
                (op_id,),
            )
            row = await cursor.fetchone()

            if row is None:
                return None

            files = [OperationFile.from_dict(f) for f in json.loads(row["files_json"])]

            return OperationLogEntry(
                op_id=row["op_id"],
                op_type=row["op_type"],
                files=files,
                total_size=row["total_size"],
                file_count=row["file_count"],
                status=row["status"],
                can_undo=bool(row["can_undo"]),
                created_at=row["created_at"],
                undone_at=row["undone_at"] or "",
                error_message=row["error_message"] or "",
            )

    async def undo_operation(self, op_id: str) -> UndoResult:
        """撤销操作

        仅支持 move 和 trash 操作的撤销。

        Args:
            op_id: 操作 ID

        Returns:
            撤销结果
        """
        entry = await self.get_log(op_id)

        if entry is None:
            return UndoResult(
                op_id=op_id,
                success=False,
                error_message="操作记录不存在",
                error_code="not_found",
            )

        # 先检查是否已撤销
        if entry.undone_at:
            return UndoResult(
                op_id=op_id,
                success=False,
                error_message="操作已被撤销",
                error_code="already_undone",
            )

        # 再检查是否可撤销（delete 操作不可撤销）
        if not entry.can_undo:
            return UndoResult(
                op_id=op_id,
                success=False,
                error_message=f"操作类型 {entry.op_type} 不支持撤销",
                error_code="not_undoable",
            )

        # 执行撤销
        restored_count = 0
        failed_count = 0

        for file in entry.files:
            try:
                success = await self._restore_file(entry.op_type, file)
                if success:
                    restored_count += 1
                else:
                    failed_count += 1
            except Exception as e:
                logger.fail(
                    "恢复文件失败 - 文件ID=%s 错误=%s：详情见字段。",
                    file.file_id,
                    str(e),
                )
                failed_count += 1

        success = failed_count == 0
        error_message = ""
        error_code = ""
        if failed_count > 0:
            error_message = f"部分文件恢复失败: {failed_count}/{entry.file_count}"
            error_code = "partial_failure"

        if success:
            async with self._connection() as conn:
                await conn.execute(
                    """
                    UPDATE operation_logs
                    SET undone_at = ?, can_undo = 0
                    WHERE op_id = ?
                    """,
                    (datetime.now(timezone.utc).replace(microsecond=0).isoformat(), op_id),
                )
                await conn.commit()

        logger.ok(
            "撤销操作完成 - ID=%s 恢复=%d 失败=%d",
            op_id,
            restored_count,
            failed_count,
        )

        return UndoResult(
            op_id=op_id,
            success=success,
            restored_count=restored_count,
            failed_count=failed_count,
            error_message=error_message,
            error_code=error_code,
        )

    async def _restore_file(self, op_type: str, file: OperationFile) -> bool:
        """恢复单个文件

        Args:
            op_type: 操作类型
            file: 文件信息

        Returns:
            是否成功
        """
        if self._cloud115_ops is None:
            logger.warn(
                "⚠️ 撤销恢复已拒绝：缺少 115 文件操作客户端，不能模拟恢复成功。建议配置 CLOUD115_COOKIE 后重试。",
                文件ID=file.file_id,
                原路径=file.original_path,
            )
            return False

        try:
            if op_type == "move":
                # move 日志里的 target_path 记录的是目标目录 cid（字符串表示），
                # 撤销时应移动回该目录而不是对原路径做 dirname。
                return await self._cloud115_ops.move_file(
                    file.file_id,
                    int(str(file.target_path).strip()),
                )
            elif op_type == "trash":
                # 从回收站恢复
                return await self._cloud115_ops.restore_from_trash(file.file_id)
            else:
                return False
        except Exception as e:
            logger.fail(
                "恢复文件失败 - 文件ID=%s 错误=%s：详情见字段。",
                file.file_id,
                str(e),
            )
            return False

    async def cleanup_old_logs(self, days: int = LOG_RETENTION_DAYS) -> int:
        """清理旧日志

        Args:
            days: 保留天数

        Returns:
            删除的记录数
        """
        async with self._connection() as conn:
            cutoff_date = datetime.now(timezone.utc) - timedelta(days=days)
            cutoff_utc = cutoff_date.astimezone(timezone.utc).replace(tzinfo=None)

            cursor = await conn.execute("SELECT op_id, created_at FROM operation_logs")
            rows = await cursor.fetchall()
            delete_ids = [row["op_id"] for row in rows if _operation_time_sort_key(row["created_at"]) < cutoff_utc]
            deleted = 0
            if delete_ids:
                await conn.executemany(
                    "DELETE FROM operation_logs WHERE op_id = ?",
                    [(op_id,) for op_id in delete_ids],
                )
                deleted = len(delete_ids)
            await conn.commit()

            if deleted > 0:
                logger.ok("清理旧操作日志 - 删除=%d 条", deleted)

            return deleted

    async def get_stats(self) -> dict:
        """获取操作日志统计

        Returns:
            统计信息
        """
        async with self._connection() as conn:
            # 总数
            cursor = await conn.execute("SELECT COUNT(*) FROM operation_logs")
            total = (await cursor.fetchone())[0]

            # 按类型统计
            cursor = await conn.execute(
                """
                SELECT op_type, COUNT(*) as count, SUM(total_size) as size
                FROM operation_logs
                GROUP BY op_type
            """
            )
            by_type = {
                row["op_type"]: {
                    "count": row["count"],
                    "size": row["size"] or 0,
                }
                for row in await cursor.fetchall()
            }

            # 可撤销数量
            cursor = await conn.execute("SELECT COUNT(*) FROM operation_logs WHERE can_undo = 1 AND undone_at IS NULL")
            undoable = (await cursor.fetchone())[0]

            return {
                "total": total,
                "by_type": by_type,
                "undoable": undoable,
            }

    async def close(self) -> None:
        """No-op.

        Connections are opened/closed per operation for loop-safety.
        This method remains for API compatibility.
        """
        return


# 全局单例
_operationlogstore: Optional[OperationLogStore] = None


def get_operation_log_store(db_path: Optional[str] = None, cloud115_ops: Optional[Any] = None) -> OperationLogStore:
    """获取全局 OperationLogStore 单例"""
    global _operationlogstore
    if _operationlogstore is None:
        _operationlogstore = OperationLogStore(db_path, cloud115_ops)
    return _operationlogstore


def reset_operation_log_store() -> None:
    """重置单例（仅用于测试）"""
    global _operationlogstore
    _operationlogstore = None
