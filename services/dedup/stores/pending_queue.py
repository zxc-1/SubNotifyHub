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

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional, Tuple, cast

if TYPE_CHECKING:  # pragma: no cover
    from core.db.async_pool import AsyncConnectionPool  # noqa: F401
from core.data_paths import resolve_file_with_data_fallback
from core.db.aiosqlite_lifecycle import close_aiosqlite_connection
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from core.time_utils import parse_iso_datetime_utc

from ..models.media import MediaFile
from ..models.pending import PendingItem

try:
    import aiosqlite  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    aiosqlite = None  # type: ignore


biz = get_biz_logger(__name__)

# 默认数据库路径
DEFAULT_DB_PATH = "data/dedup/pending_queue.db"


def _default_db_path() -> str:
    resolved, _used_fallback = resolve_file_with_data_fallback(DEFAULT_DB_PATH, fallback_name="dedup/pending_queue.db")
    return str(resolved)


def _pending_time_sort_key(value: str) -> datetime:
    parsed = parse_iso_datetime_utc(value)
    return parsed if parsed is not None else datetime.min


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
        self._db_path = db_path or _default_db_path()
        self._whitelist_manager = whitelist_manager
        # NOTE: Do NOT cache asyncio.Lock / aiosqlite.Connection / async pools here.
        # Property tests may run with different event loops (or be interrupted),
        # and caching loop-bound objects leads to flaky failures.
        self._pool: Optional["AsyncConnectionPool"] = None  # deprecated
        self._conn: Optional[Any] = None  # deprecated
        self._lock = None  # deprecated

    def _ensure_db_dir(self) -> None:
        """确保数据库目录存在"""
        db_dir = os.path.dirname(self._db_path)
        if db_dir:
            Path(db_dir).mkdir(parents=True, exist_ok=True)

    async def _get_connection(self) -> Any:
        """获取数据库连接（每次调用创建新连接，用完即关）。

        property 测试会反复创建新的 event loop；缓存 asyncio.Lock/Connection/Pool 会导致跨 loop 复用并随机失败。
        """
        if aiosqlite is None:
            raise ConfigurationError("缺少依赖 aiosqlite：无法使用异步 dedup 存储。请安装 requirements 中的 aiosqlite。")
        self._ensure_db_dir()
        conn = await aiosqlite.connect(self._db_path)
        conn.row_factory = aiosqlite.Row
        await self._init_schema(conn)
        return conn

    async def _init_schema(self, conn: Any) -> None:
        """初始化数据库表结构"""

        await conn.execute(
            """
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
        """
        )

        # 创建索引
        await conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_status ON pending_items(status)
        """
        )
        await conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_created_at ON pending_items(created_at)
        """
        )

        await conn.commit()

    async def add(self, item: PendingItem) -> PendingItem:
        """添加待确认条目

        Args:
            item: 待确认条目

        Returns:
            添加的条目

        Validates: Requirement 20.2
        """
        conn = await self._get_connection()
        try:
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

        finally:
            await close_aiosqlite_connection(conn)

    async def get(self, item_id: str) -> Optional[PendingItem]:
        """获取待确认条目

        Args:
            item_id: 条目 ID

        Returns:
            待确认条目，不存在返回 None
        """
        conn = await self._get_connection()
        try:
            cursor = await conn.execute(
                "SELECT * FROM pending_items WHERE item_id = ?",
                (item_id,),
            )
            row = await cursor.fetchone()

            if row is None:
                return None

            return self._row_to_item(row)

        finally:
            await close_aiosqlite_connection(conn)

    def _row_to_item(self, row: Any) -> PendingItem:
        """将数据库行转换为 PendingItem"""
        new_file = MediaFile.from_json(row["new_file_json"])
        existing_files = [MediaFile.from_dict(f) for f in json.loads(row["existing_files_json"])]
        match_type = cast(Literal["sha1", "media_id", "similarity"], row["match_type"])
        status = cast(Literal["pending", "approved", "rejected", "expired"], row["status"])

        return PendingItem(
            item_id=row["item_id"],
            new_file=new_file,
            existing_files=existing_files,
            match_type=match_type,
            similarity_score=row["similarity_score"],
            status=status,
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
        conn = await self._get_connection()
        try:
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
            """
            cursor = await conn.execute(data_sql, params)
            rows = await cursor.fetchall()

            items = [self._row_to_item(row) for row in rows]
            items.sort(key=lambda item: (_pending_time_sort_key(item.created_at), item.item_id), reverse=True)

            return items[offset : offset + page_size], total

        finally:
            await close_aiosqlite_connection(conn)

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
        if action not in {"keep_new", "keep_old", "merge"}:
            raise ValueError(f"invalid pending approve action: {action}")

        conn = await self._get_connection()
        try:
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

        finally:
            await close_aiosqlite_connection(conn)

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
        conn = await self._get_connection()
        try:
            # 检查条目是否存在且为 pending 状态
            cursor = await conn.execute(
                "SELECT * FROM pending_items WHERE item_id = ? AND status = 'pending'",
                (item_id,),
            )
            row = await cursor.fetchone()

            if row is None:
                return None

            item = self._row_to_item(row)
            whitelist_item_id: Optional[str] = None
            whitelist_added_by_reject = False

            # 加入白名单是 reject_whitelist 的前置条件；失败时不能把条目持久化为已处理。
            if add_to_whitelist:
                if self._whitelist_manager is None:
                    raise PendingQueueError("加入白名单失败：白名单管理器未配置")
                try:
                    is_path_protected = getattr(self._whitelist_manager, "is_path_protected", None)
                    was_protected = False
                    if callable(is_path_protected):
                        was_protected = bool(await is_path_protected(item.new_file.path))
                    whitelist_item = await self._whitelist_manager.add_file(
                        item.new_file.file_id,
                        item.new_file.path,
                    )
                    whitelist_item_id = getattr(whitelist_item, "item_id", None)
                    whitelist_added_by_reject = not was_protected and bool(whitelist_item_id)
                except Exception as e:
                    biz.warn(
                        "⚠️ 加入白名单失败：待确认条目保持未处理状态，请稍后重试或人工加入白名单。",
                        事件="whitelist_add_failed",
                        文件ID=item.new_file.file_id,
                        错误=str(e),
                    )
                    raise PendingQueueError(f"加入白名单失败: {e}") from e

            # 更新状态
            resolved_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            action = "reject_whitelist" if add_to_whitelist else "reject"

            try:
                await conn.execute(
                    """
                    UPDATE pending_items
                    SET status = 'rejected', resolved_at = ?, resolved_action = ?
                    WHERE item_id = ?
                    """,
                    (resolved_at, action, item_id),
                )
                await conn.commit()
            except Exception:
                if whitelist_added_by_reject and whitelist_item_id and self._whitelist_manager is not None:
                    remove = getattr(self._whitelist_manager, "remove", None)
                    if callable(remove):
                        try:
                            await remove(whitelist_item_id)
                        except Exception as rollback_exc:
                            biz.warn(
                                "⚠️ 回滚白名单失败：待确认条目拒绝状态未保存，请人工清理白名单残留后重试。",
                                事件="whitelist_rollback_failed",
                                条目ID=item_id,
                                白名单ID=whitelist_item_id,
                                错误=str(rollback_exc),
                            )
                raise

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

        finally:
            await close_aiosqlite_connection(conn)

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
        conn = await self._get_connection()
        try:
            # 总数
            cursor = await conn.execute("SELECT COUNT(*) FROM pending_items")
            total = (await cursor.fetchone())[0]

            # 按状态统计
            cursor = await conn.execute(
                """
                SELECT status, COUNT(*) as count
                FROM pending_items
                GROUP BY status
            """
            )
            by_status = {row["status"]: row["count"] for row in await cursor.fetchall()}

            # 按匹配类型统计
            cursor = await conn.execute(
                """
                SELECT match_type, COUNT(*) as count
                FROM pending_items
                WHERE status = 'pending'
                GROUP BY match_type
            """
            )
            by_match_type = {row["match_type"]: row["count"] for row in await cursor.fetchall()}

            return {
                "total": total,
                "pending": by_status.get("pending", 0),
                "approved": by_status.get("approved", 0),
                "rejected": by_status.get("rejected", 0),
                "by_match_type": by_match_type,
            }

        finally:
            await close_aiosqlite_connection(conn)

    async def delete(self, item_id: str) -> bool:
        """删除条目

        Args:
            item_id: 条目 ID

        Returns:
            是否删除成功
        """
        conn = await self._get_connection()
        try:
            cursor = await conn.execute(
                "DELETE FROM pending_items WHERE item_id = ?",
                (item_id,),
            )
            deleted = cursor.rowcount > 0
            await conn.commit()

            if deleted:
                biz.ok("✅ 待确认条目已删除", 事件="pending_item_deleted", 条目ID=item_id)

            return deleted

        finally:
            await close_aiosqlite_connection(conn)

    async def cleanup_resolved(self, days: int = 30) -> int:
        """清理已处理的旧条目

        Args:
            days: 保留天数

        Returns:
            删除的条目数
        """
        conn = await self._get_connection()
        try:
            from datetime import timedelta

            cutoff_dt = (datetime.now(timezone.utc) - timedelta(days=days)).replace(tzinfo=None)
            cursor = await conn.execute(
                """
                SELECT item_id, resolved_at
                FROM pending_items
                WHERE status != 'pending'
                """
            )
            rows = await cursor.fetchall()
            stale_item_ids = [str(row["item_id"]) for row in rows if (parsed := parse_iso_datetime_utc(row["resolved_at"])) is not None and parsed < cutoff_dt]

            if not stale_item_ids:
                return 0

            placeholders = ", ".join("?" for _ in stale_item_ids)
            delete_cursor = await conn.execute(
                f"DELETE FROM pending_items WHERE item_id IN ({placeholders})",
                tuple(stale_item_ids),
            )
            deleted = delete_cursor.rowcount
            await conn.commit()

            if deleted > 0:
                biz.ok(
                    "✅ 待确认队列清理完成",
                    事件="pending_queue_cleaned",
                    删除数量=deleted,
                    保留天数=days,
                )

            return deleted

        finally:
            await close_aiosqlite_connection(conn)

    async def exists(self, item_id: str) -> bool:
        """检查条目是否存在

        Args:
            item_id: 条目 ID

        Returns:
            是否存在
        """
        conn = await self._get_connection()
        try:
            cursor = await conn.execute(
                "SELECT 1 FROM pending_items WHERE item_id = ? LIMIT 1",
                (item_id,),
            )
            return (await cursor.fetchone()) is not None

        finally:
            await close_aiosqlite_connection(conn)

    async def close(self) -> None:
        """关闭存储（当前实现每次操作独立连接，因此无需显式关闭）。"""
        return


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
