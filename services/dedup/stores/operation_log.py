"""操作日志存储服务

使用 SQLite 存储操作日志，支持：
- 记录所有清理操作
- 查询操作日志（分页、按时间筛选）
- 撤销操作（仅支持 move/trash）
- 自动清理旧日志（30天）
"""

from __future__ import annotations

import asyncio
import json
import os
try:
    import aiosqlite  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    aiosqlite = None  # type: ignore
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, List, Optional, Tuple, TYPE_CHECKING

from core.logging import get_biz_logger_adapter
from core.exceptions.base import ConfigurationError
from core.db.pool_manager import get_async_pool
from ..models import OperationFile, OperationLogEntry, UndoResult

if TYPE_CHECKING:
    from core.db.async_pool import AsyncConnectionPool

logger = get_biz_logger_adapter(__name__)

# 默认数据库路径
DEFAULT_DB_PATH = "data/dedup/operations.db"

# 日志保留天数
LOG_RETENTION_DAYS = 30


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
        self._db_path = db_path or DEFAULT_DB_PATH
        self._cloud115_ops = cloud115_ops
        self._pool: Optional["AsyncConnectionPool"] = None
        self._conn: Optional[aiosqlite.Connection] = None
        self._lock = asyncio.Lock()
    
    def _ensure_db_dir(self) -> None:
        """确保数据库目录存在"""
        db_dir = os.path.dirname(self._db_path)
        if db_dir:
            Path(db_dir).mkdir(parents=True, exist_ok=True)
    
    async def _get_connection(self) -> aiosqlite.Connection:
        """获取数据库连接（通过全局异步连接池租用并复用）。

        说明：本 Store 复用单一连接，并用 self._lock 串行化访问，避免同一连接并发使用。
        """
        if aiosqlite is None:
            raise ConfigurationError(
                "缺少依赖 aiosqlite：无法使用异步 dedup 存储。请安装 requirements 中的 aiosqlite。"
            )
        if self._conn is None:
            self._ensure_db_dir()
            if self._pool is None:
                self._pool = get_async_pool(self._db_path)
            self._conn = await self._pool.acquire()
            self._conn.row_factory = aiosqlite.Row
            await self._init_schema()
        return self._conn

    async def _init_schema(self) -> None:
        """初始化数据库表结构"""
        conn = self._conn
        if conn is None:
            return
        
        await conn.execute("""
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
        """)
        
        # 创建索引
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_created_at ON operation_logs(created_at)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_op_type ON operation_logs(op_type)
        """)
        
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
        async with self._lock:
            conn = await self._get_connection()
            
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
                entry.op_id, entry.op_type, entry.file_count,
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
        async with self._lock:
            conn = await self._get_connection()
            
            # 构建查询条件
            conditions = []
            params = []
            
            if op_type:
                conditions.append("op_type = ?")
                params.append(op_type)
            
            if start_date:
                conditions.append("created_at >= ?")
                params.append(start_date)
            
            if end_date:
                conditions.append("created_at <= ?")
                params.append(end_date)
            
            where_clause = ""
            if conditions:
                where_clause = "WHERE " + " AND ".join(conditions)
            
            # 查询总数
            count_sql = f"SELECT COUNT(*) FROM operation_logs {where_clause}"
            cursor = await conn.execute(count_sql, params)
            total = (await cursor.fetchone())[0]
            
            # 查询数据
            offset = (page - 1) * page_size
            data_sql = f"""
                SELECT * FROM operation_logs 
                {where_clause}
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
            """
            cursor = await conn.execute(data_sql, params + [page_size, offset])
            rows = await cursor.fetchall()
            
            entries = []
            for row in rows:
                files = [
                    OperationFile.from_dict(f)
                    for f in json.loads(row["files_json"])
                ]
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
                entries.append(entry)
            
            return entries, total
    
    async def get_log(self, op_id: str) -> Optional[OperationLogEntry]:
        """获取单条操作日志
        
        Args:
            op_id: 操作 ID
            
        Returns:
            日志条目，不存在则返回 None
        """
        async with self._lock:
            conn = await self._get_connection()
            
            cursor = await conn.execute(
                "SELECT * FROM operation_logs WHERE op_id = ?",
                (op_id,),
            )
            row = await cursor.fetchone()
            
            if row is None:
                return None
            
            files = [
                OperationFile.from_dict(f)
                for f in json.loads(row["files_json"])
            ]
            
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
            )
        
        # 先检查是否已撤销
        if entry.undone_at:
            return UndoResult(
                op_id=op_id,
                success=False,
                error_message="操作已被撤销",
            )
        
        # 再检查是否可撤销（delete 操作不可撤销）
        if not entry.can_undo:
            return UndoResult(
                op_id=op_id,
                success=False,
                error_message=f"操作类型 {entry.op_type} 不支持撤销",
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
                    "恢复文件失败 - 文件ID=%s 错误=%s",
                    file.file_id, str(e),
                )
                failed_count += 1
        
        # 更新日志状态
        async with self._lock:
            conn = await self._get_connection()
            await conn.execute(
                """
                UPDATE operation_logs 
                SET undone_at = ?, can_undo = 0
                WHERE op_id = ?
                """,
                (datetime.now(timezone.utc).replace(microsecond=0).isoformat(), op_id),
            )
            await conn.commit()
        
        success = failed_count == 0
        error_message = ""
        if failed_count > 0:
            error_message = f"部分文件恢复失败: {failed_count}/{entry.file_count}"
        
        logger.ok(
            "撤销操作完成 - ID=%s 恢复=%d 失败=%d",
            op_id, restored_count, failed_count,
        )
        
        return UndoResult(
            op_id=op_id,
            success=success,
            restored_count=restored_count,
            failed_count=failed_count,
            error_message=error_message,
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
            # 没有实际的操作客户端，模拟成功
            logger.detail(
                "模拟恢复文件 - 文件ID=%s 原路径=%s",
                file.file_id, file.original_path,
            )
            return True
        
        try:
            if op_type == "move":
                # 从目标路径移回原路径
                return await self._cloud115_ops.move_file(
                    file.file_id,
                    os.path.dirname(file.original_path),
                )
            elif op_type == "trash":
                # 从回收站恢复
                return await self._cloud115_ops.restore_from_trash(file.file_id)
            else:
                return False
        except Exception as e:
            logger.fail(
                "恢复文件失败 - 文件ID=%s 错误=%s",
                file.file_id, str(e),
            )
            return False
    
    async def cleanup_old_logs(self, days: int = LOG_RETENTION_DAYS) -> int:
        """清理旧日志
        
        Args:
            days: 保留天数
            
        Returns:
            删除的记录数
        """
        async with self._lock:
            conn = await self._get_connection()
            
            cutoff_date = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
            
            cursor = await conn.execute(
                "DELETE FROM operation_logs WHERE created_at < ?",
                (cutoff_date,),
            )
            deleted = cursor.rowcount
            await conn.commit()
            
            if deleted > 0:
                logger.ok("清理旧操作日志 - 删除=%d 条", deleted)
            
            return deleted
    
    async def get_stats(self) -> dict:
        """获取操作日志统计
        
        Returns:
            统计信息
        """
        async with self._lock:
            conn = await self._get_connection()
            
            # 总数
            cursor = await conn.execute("SELECT COUNT(*) FROM operation_logs")
            total = (await cursor.fetchone())[0]
            
            # 按类型统计
            cursor = await conn.execute("""
                SELECT op_type, COUNT(*) as count, SUM(total_size) as size
                FROM operation_logs
                GROUP BY op_type
            """)
            by_type = {
                row["op_type"]: {
                    "count": row["count"],
                    "size": row["size"] or 0,
                }
                for row in await cursor.fetchall()
            }
            
            # 可撤销数量
            cursor = await conn.execute(
                "SELECT COUNT(*) FROM operation_logs WHERE can_undo = 1 AND undone_at IS NULL"
            )
            undoable = (await cursor.fetchone())[0]
            
            return {
                "total": total,
                "by_type": by_type,
                "undoable": undoable,
            }
    
    async def close(self) -> None:
        """关闭数据库连接（归还到连接池，best-effort）。"""
        async with self._lock:
            if self._conn is None:
                return
            conn = self._conn
            self._conn = None
            try:
                if self._pool is not None:
                    await self._pool.release(conn)
                else:
                    await conn.close()
            except Exception:
                logger.debug("Failed to release/close operation log DB connection", exc_info=True)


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
