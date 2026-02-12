"""待确认队列管理器

管理入库监控检测到重复时的待确认队列，支持：
- 添加待确认条目
- 查询待确认列表
- 确认/拒绝操作
- 批量操作
- 集成白名单（拒绝时可选加入白名单）

Validates: Requirements 20.1, 20.2, 20.3, 20.4, 20.5, 20.6, 20.7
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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

from core.logging import get_biz_logger
from core.db.pool_manager import get_async_pool
from core.exceptions.base import ConfigurationError

from ..models.pending import PendingItem
from ..models.media import MediaFile

biz = get_biz_logger(__name__)

# 默认数据库路径
DEFAULT_DB_PATH = "data/dedup/pending_queue.db"


class PendingQueueError(Exception):
    """待确认队列错误"""
    pass


class PendingQueue:
    """待确认队列管理器
    
    使用 SQLite 存储待确认队列，支持 CRUD 操作和批量处理。
    
    Validates: Requirements 20.1, 20.2, 20.3, 20.4, 20.5, 20.6, 20.7
    """
    
    def __init__(
        self,
        db_path: Optional[str] = None,
        whitelist_manager: Optional[Any] = None,
    ) -> None:
        """初始化待确认队列
        
        Args:
            db_path: 数据库文件路径，默认为 data/dedup/pending_queue.db
            whitelist_manager: 白名单管理器（用于拒绝时加入白名单）
        """
        self._db_path = db_path or DEFAULT_DB_PATH
        self._whitelist_manager = whitelist_manager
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
            CREATE TABLE IF NOT EXISTS pending_items (
                item_id TEXT PRIMARY KEY,
                new_file_json TEXT NOT NULL,
                existing_files_json TEXT NOT NULL,
                match_type TEXT NOT NULL,
                similarity_score REAL NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                resolved_at TEXT,
                resolved_action TEXT
            )
        """)
        
        # 创建索引
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_status ON pending_items(status)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_created_at ON pending_items(created_at)
        """)
        
        await conn.commit()
    
    async def add(self, item: PendingItem) -> PendingItem:
        """添加待确认条目
        
        Args:
            item: 待确认条目
            
        Returns:
            添加的条目
            
        Validates: Requirement 20.2
        """
        async with self._lock:
            conn = await self._get_connection()
            
            # 生成 ID（如果没有）
            if not item.item_id:
                item.item_id = str(uuid.uuid4())
            
            new_file_json = item.new_file.to_json()
            existing_files_json = json.dumps(
                [f.to_dict() for f in item.existing_files],
                ensure_ascii=False,
            )
            
            await conn.execute(
                """
                INSERT INTO pending_items 
                (item_id, new_file_json, existing_files_json, match_type, 
                 similarity_score, status, created_at, resolved_at, resolved_action)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.item_id,
                    new_file_json,
                    existing_files_json,
                    item.match_type,
                    item.similarity_score,
                    item.status,
                    item.created_at,
                    item.resolved_at or None,
                    item.resolved_action or None,
                ),
            )
            await conn.commit()
            
            biz.ok(
                "✅ 已加入待确认队列",
                事件="pending_item_added",
                条目ID=item.item_id,
                匹配类型=item.match_type,
            )
            
            return item
    
    async def get(self, item_id: str) -> Optional[PendingItem]:
        """获取待确认条目
        
        Args:
            item_id: 条目 ID
            
        Returns:
            待确认条目，不存在返回 None
        """
        async with self._lock:
            conn = await self._get_connection()
            
            cursor = await conn.execute(
                "SELECT * FROM pending_items WHERE item_id = ?",
                (item_id,),
            )
            row = await cursor.fetchone()
            
            if row is None:
                return None
            
            return self._row_to_item(row)
    
    def _row_to_item(self, row: aiosqlite.Row) -> PendingItem:
        """将数据库行转换为 PendingItem"""
        new_file = MediaFile.from_json(row["new_file_json"])
        existing_files = [
            MediaFile.from_dict(f)
            for f in json.loads(row["existing_files_json"])
        ]
        
        return PendingItem(
            item_id=row["item_id"],
            new_file=new_file,
            existing_files=existing_files,
            match_type=row["match_type"],
            similarity_score=row["similarity_score"],
            status=row["status"],
            created_at=row["created_at"],
            resolved_at=row["resolved_at"] or "",
            resolved_action=row["resolved_action"] or "",
        )
    
    async def list_pending(
        self,
        page: int = 1,
        page_size: int = 20,
        status: Optional[str] = None,
    ) -> Tuple[List[PendingItem], int]:
        """获取待确认列表
        
        Args:
            page: 页码（从 1 开始）
            page_size: 每页数量
            status: 状态筛选（默认只返回 pending）
            
        Returns:
            (条目列表, 总数)
            
        Validates: Requirement 20.3
        """
        async with self._lock:
            conn = await self._get_connection()
            
            # 构建查询条件
            conditions = []
            params = []
            
            if status:
                conditions.append("status = ?")
                params.append(status)
            else:
                # 默认只返回 pending 状态
                conditions.append("status = ?")
                params.append("pending")
            
            where_clause = "WHERE " + " AND ".join(conditions)
            
            # 查询总数
            count_sql = f"SELECT COUNT(*) FROM pending_items {where_clause}"
            cursor = await conn.execute(count_sql, params)
            total = (await cursor.fetchone())[0]
            
            # 查询数据
            offset = (page - 1) * page_size
            data_sql = f"""
                SELECT * FROM pending_items 
                {where_clause}
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
            """
            cursor = await conn.execute(data_sql, params + [page_size, offset])
            rows = await cursor.fetchall()
            
            items = [self._row_to_item(row) for row in rows]
            
            return items, total

    async def approve(
        self,
        item_id: str,
        action: Literal["keep_new", "keep_old", "merge"] = "keep_new",
    ) -> Optional[PendingItem]:
        """确认待确认条目
        
        Args:
            item_id: 条目 ID
            action: 处理动作
            
        Returns:
            更新后的条目，不存在返回 None
            
        Validates: Requirement 20.4
        """
        async with self._lock:
            conn = await self._get_connection()
            
            # 检查条目是否存在且为 pending 状态
            cursor = await conn.execute(
                "SELECT * FROM pending_items WHERE item_id = ? AND status = 'pending'",
                (item_id,),
            )
            row = await cursor.fetchone()
            
            if row is None:
                return None
            
            # 更新状态
            resolved_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            await conn.execute(
                """
                UPDATE pending_items 
                SET status = 'approved', resolved_at = ?, resolved_action = ?
                WHERE item_id = ?
                """,
                (resolved_at, action, item_id),
            )
            await conn.commit()
            
            biz.ok(
                "✅ 待确认条目已批准",
                事件="pending_item_approved",
                条目ID=item_id,
                动作=action,
            )
            
            # 返回更新后的条目
            item = self._row_to_item(row)
            item.status = "approved"
            item.resolved_at = resolved_at
            item.resolved_action = action
            
            return item
    
    async def reject(
        self,
        item_id: str,
        add_to_whitelist: bool = False,
    ) -> Optional[PendingItem]:
        """拒绝待确认条目
        
        Args:
            item_id: 条目 ID
            add_to_whitelist: 是否将新文件加入白名单
            
        Returns:
            更新后的条目，不存在返回 None
            
        Validates: Requirements 20.5, 20.6
        """
        async with self._lock:
            conn = await self._get_connection()
            
            # 检查条目是否存在且为 pending 状态
            cursor = await conn.execute(
                "SELECT * FROM pending_items WHERE item_id = ? AND status = 'pending'",
                (item_id,),
            )
            row = await cursor.fetchone()
            
            if row is None:
                return None
            
            item = self._row_to_item(row)
            
            # 更新状态
            resolved_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            action = "reject_whitelist" if add_to_whitelist else "reject"
            
            await conn.execute(
                """
                UPDATE pending_items 
                SET status = 'rejected', resolved_at = ?, resolved_action = ?
                WHERE item_id = ?
                """,
                (resolved_at, action, item_id),
            )
            await conn.commit()
            
            # 加入白名单
            if add_to_whitelist and self._whitelist_manager:
                try:
                    await self._whitelist_manager.add_file(
                        item.new_file.file_id,
                        item.new_file.path,
                    )
                except Exception as e:
                    biz.warning(
                        "⚠️ 加入白名单失败（已忽略，不影响条目处理结果）",
                        事件="whitelist_add_failed",
                        文件ID=item.new_file.file_id,
                        错误=str(e),
                    )
            
            biz.ok(
                "✅ 待确认条目已拒绝",
                事件="pending_item_rejected",
                条目ID=item_id,
                已加入白名单=add_to_whitelist,
            )
            
            item.status = "rejected"
            item.resolved_at = resolved_at
            item.resolved_action = action
            
            return item
    
    async def batch_approve(
        self,
        item_ids: List[str],
        action: Literal["keep_new", "keep_old", "merge"] = "keep_new",
    ) -> Dict[str, Any]:
        """批量确认
        
        Args:
            item_ids: 条目 ID 列表
            action: 处理动作
            
        Returns:
            批量操作结果
            
        Validates: Requirement 20.4
        """
        success_count = 0
        failed_count = 0
        failed_ids = []
        
        for item_id in item_ids:
            result = await self.approve(item_id, action)
            if result:
                success_count += 1
            else:
                failed_count += 1
                failed_ids.append(item_id)
        
        biz.ok(
            "✅ 批量批准完成",
            事件="batch_approve_completed",
            总数=len(item_ids),
            成功=success_count,
            失败=failed_count,
        )
        
        return {
            "total": len(item_ids),
            "success_count": success_count,
            "failed_count": failed_count,
            "failed_ids": failed_ids,
        }
    
    async def batch_reject(
        self,
        item_ids: List[str],
        add_to_whitelist: bool = False,
    ) -> Dict[str, Any]:
        """批量拒绝
        
        Args:
            item_ids: 条目 ID 列表
            add_to_whitelist: 是否将新文件加入白名单
            
        Returns:
            批量操作结果
            
        Validates: Requirement 20.5
        """
        success_count = 0
        failed_count = 0
        failed_ids = []
        
        for item_id in item_ids:
            result = await self.reject(item_id, add_to_whitelist)
            if result:
                success_count += 1
            else:
                failed_count += 1
                failed_ids.append(item_id)
        
        biz.ok(
            "✅ 批量拒绝完成",
            事件="batch_reject_completed",
            总数=len(item_ids),
            成功=success_count,
            失败=failed_count,
        )
        
        return {
            "total": len(item_ids),
            "success_count": success_count,
            "failed_count": failed_count,
            "failed_ids": failed_ids,
        }
    
    async def get_stats(self) -> Dict[str, Any]:
        """获取队列统计
        
        Returns:
            统计信息
        """
        async with self._lock:
            conn = await self._get_connection()
            
            # 总数
            cursor = await conn.execute("SELECT COUNT(*) FROM pending_items")
            total = (await cursor.fetchone())[0]
            
            # 按状态统计
            cursor = await conn.execute("""
                SELECT status, COUNT(*) as count
                FROM pending_items
                GROUP BY status
            """)
            by_status = {row["status"]: row["count"] for row in await cursor.fetchall()}
            
            # 按匹配类型统计
            cursor = await conn.execute("""
                SELECT match_type, COUNT(*) as count
                FROM pending_items
                WHERE status = 'pending'
                GROUP BY match_type
            """)
            by_match_type = {row["match_type"]: row["count"] for row in await cursor.fetchall()}
            
            return {
                "total": total,
                "pending": by_status.get("pending", 0),
                "approved": by_status.get("approved", 0),
                "rejected": by_status.get("rejected", 0),
                "by_match_type": by_match_type,
            }
    
    async def delete(self, item_id: str) -> bool:
        """删除条目
        
        Args:
            item_id: 条目 ID
            
        Returns:
            是否删除成功
        """
        async with self._lock:
            conn = await self._get_connection()
            
            cursor = await conn.execute(
                "DELETE FROM pending_items WHERE item_id = ?",
                (item_id,),
            )
            deleted = cursor.rowcount > 0
            await conn.commit()
            
            if deleted:
                biz.ok("✅ 待确认条目已删除", 事件="pending_item_deleted", 条目ID=item_id)
            
            return deleted
    
    async def cleanup_resolved(self, days: int = 30) -> int:
        """清理已处理的旧条目
        
        Args:
            days: 保留天数
            
        Returns:
            删除的条目数
        """
        async with self._lock:
            conn = await self._get_connection()
            
            from datetime import timedelta
            cutoff_date = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
            
            cursor = await conn.execute(
                """
                DELETE FROM pending_items 
                WHERE status != 'pending' AND resolved_at < ?
                """,
                (cutoff_date,),
            )
            deleted = cursor.rowcount
            await conn.commit()
            
            if deleted > 0:
                biz.ok(
                    "✅ 待确认队列清理完成",
                    事件="pending_queue_cleaned",
                    删除数量=deleted,
                    保留天数=days,
                )
            
            return deleted
    
    async def exists(self, item_id: str) -> bool:
        """检查条目是否存在
        
        Args:
            item_id: 条目 ID
            
        Returns:
            是否存在
        """
        async with self._lock:
            conn = await self._get_connection()
            
            cursor = await conn.execute(
                "SELECT 1 FROM pending_items WHERE item_id = ? LIMIT 1",
                (item_id,),
            )
            return (await cursor.fetchone()) is not None
    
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
                biz.debug("Failed to release/close pending queue DB connection", exc_info=True)


# 全局单例
_pendingqueue: Optional[PendingQueue] = None

def get_pending_queue(db_path: Optional[str] = None, whitelist_manager: Optional[Any] = None) -> PendingQueue:
    """获取全局 PendingQueue 单例"""
    global _pendingqueue
    if _pendingqueue is None:
        _pendingqueue = PendingQueue(db_path, whitelist_manager)
    return _pendingqueue


def reset_pending_queue() -> None:
    """重置单例（仅用于测试）"""
    global _pendingqueue
    _pendingqueue = None
