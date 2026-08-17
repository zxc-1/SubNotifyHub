"""扫描结果持久化存储

使用 SQLite 存储扫描结果，支持：
- 保存扫描结果（包含重复组列表）
- 加载历史扫描结果
- 查看历史扫描记录列表
- 删除历史扫描记录
- 自动清理旧记录（90天）

Validates: Requirements 19.1, 19.2, 19.3, 19.4, 19.5, 19.6
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

if TYPE_CHECKING:  # pragma: no cover
    from core.db.async_pool import AsyncConnectionPool  # noqa: F401
from core.data_paths import resolve_file_with_data_fallback
from core.db.aiosqlite_lifecycle import close_aiosqlite_connection
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from core.time_utils import parse_iso_datetime_utc

from ..models.media import DuplicateGroup
from ..models.scan import ScanOptions

try:
    import aiosqlite  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    aiosqlite = None  # type: ignore


biz = get_biz_logger(__name__)

# 默认数据库路径
DEFAULT_DB_PATH = "/data/dedup/scan_history.db"


def _default_db_path() -> str:
    resolved, _used_fallback = resolve_file_with_data_fallback(DEFAULT_DB_PATH, fallback_name="dedup/scan_history.db")
    return str(resolved)


# 历史记录保留天数
HISTORY_RETENTION_DAYS = 90

SUMMARY_QUERY_COLUMNS = ("duplicate_groups", "reclaimable_size")


async def ensure_dedup_index_schema(conn: Any) -> None:
    """Ensure materialized dedup result and STRM catalog tables exist.

    The standalone index stores and ScanStore share this initializer so every
    connection sees the same schema.  It deliberately does not commit: callers
    decide whether the schema work belongs to their own transaction.
    """

    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS strm_catalog (
            strm_path TEXT PRIMARY KEY,
            target_url TEXT NOT NULL DEFAULT '',
            playback_identity TEXT NOT NULL DEFAULT '',
            cloud115_reference TEXT,
            cloud115_file_id TEXT,
            cloud115_parent_cid INTEGER,
            ownership_hint TEXT NOT NULL DEFAULT '',
            verified_account_identity TEXT,
            media_key TEXT NOT NULL DEFAULT '',
            loose_key TEXT NOT NULL DEFAULT '',
            poster_path TEXT,
            mtime_ns INTEGER,
            size_bytes INTEGER NOT NULL DEFAULT 0,
            indexed_at TEXT NOT NULL
        )
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dedup_result_groups (
            task_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            media_title TEXT NOT NULL DEFAULT '',
            media_id TEXT NOT NULL DEFAULT '',
            media_type TEXT NOT NULL DEFAULT 'movie',
            match_type TEXT NOT NULL DEFAULT 'media_id',
            file_count INTEGER NOT NULL DEFAULT 0,
            total_size INTEGER NOT NULL DEFAULT 0,
            reclaimable_size INTEGER NOT NULL DEFAULT 0,
            recommended_file_id TEXT NOT NULL DEFAULT '',
            best_score REAL NOT NULL DEFAULT 0,
            worst_score REAL NOT NULL DEFAULT 0,
            poster_path TEXT,
            payload_json TEXT NOT NULL DEFAULT '{}',
            PRIMARY KEY (task_id, group_id)
        )
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dedup_result_files (
            task_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            file_id TEXT NOT NULL,
            path TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL DEFAULT '',
            size_bytes INTEGER NOT NULL DEFAULT 0,
            data_source TEXT NOT NULL DEFAULT '115',
            parent_cid INTEGER,
            is_recommended INTEGER NOT NULL DEFAULT 0,
            sha1 TEXT,
            payload_json TEXT NOT NULL DEFAULT '{}',
            provenance_json TEXT,
            PRIMARY KEY (task_id, file_id),
            FOREIGN KEY (task_id, group_id) REFERENCES dedup_result_groups(task_id, group_id) ON DELETE CASCADE
        )
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dedup_index_state (
            task_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            started_at TEXT,
            built_at TEXT,
            group_count INTEGER NOT NULL DEFAULT 0,
            file_count INTEGER NOT NULL DEFAULT 0,
            error_code TEXT NOT NULL DEFAULT '',
            error_message TEXT NOT NULL DEFAULT ''
        )
        """
    )

    await _ensure_table_column(conn, "strm_catalog", "verified_account_identity", "ALTER TABLE strm_catalog ADD COLUMN verified_account_identity TEXT")
    reference_added = await _ensure_table_column(
        conn,
        "strm_catalog",
        "cloud115_reference",
        "ALTER TABLE strm_catalog ADD COLUMN cloud115_reference TEXT",
    )
    if reference_added:
        await conn.execute("UPDATE strm_catalog SET cloud115_reference = cloud115_file_id WHERE cloud115_reference IS NULL AND cloud115_file_id IS NOT NULL")
        await conn.execute("UPDATE strm_catalog SET cloud115_file_id = NULL WHERE cloud115_file_id IS NOT NULL AND cloud115_file_id GLOB '*[^0-9]*'")
    await _ensure_table_column(conn, "dedup_result_files", "parent_cid", "ALTER TABLE dedup_result_files ADD COLUMN parent_cid INTEGER")
    await _ensure_table_column(conn, "dedup_result_files", "provenance_json", "ALTER TABLE dedup_result_files ADD COLUMN provenance_json TEXT")

    await conn.execute("CREATE INDEX IF NOT EXISTS idx_strm_catalog_identity ON strm_catalog(playback_identity)")
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_strm_catalog_cloud115_reference ON strm_catalog(cloud115_reference)")
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_strm_catalog_cloud115_file_id ON strm_catalog(cloud115_file_id)")
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_strm_catalog_media_key ON strm_catalog(media_key, loose_key)")
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_dedup_groups_sort ON dedup_result_groups(task_id, reclaimable_size DESC, group_id)")
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_dedup_groups_media ON dedup_result_groups(task_id, media_type, match_type)")
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_dedup_files_path ON dedup_result_files(task_id, path)")


async def _table_column_names(conn: Any, table: str) -> set[str]:
    cursor = await conn.execute(f"PRAGMA table_info({table})")
    rows = await cursor.fetchall()
    return {str((row["name"] if hasattr(row, "keys") else row[1]) or "").strip() for row in rows}


async def _ensure_table_column(conn: Any, table: str, column: str, alter_sql: str) -> bool:
    if column in await _table_column_names(conn, table):
        return False
    await conn.execute(alter_sql)
    return True


def _scan_time_sort_key(scan_time: str) -> datetime:
    parsed = parse_iso_datetime_utc(scan_time)
    return parsed if parsed is not None else datetime.min


@dataclass
class ScanSummary:
    """扫描结果摘要"""

    duplicate_groups: int = 0
    duplicate_files: int = 0
    reclaimable_size: int = 0
    total_scanned: int = 0
    scan_duration_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScanSummary":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ScanHistoryEntry:
    """扫描历史记录条目"""

    task_id: str
    scan_time: str  # ISO 8601 格式
    options: ScanOptions
    summary: ScanSummary
    status: str = "completed"  # completed, failed, cancelled
    error_message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "scan_time": self.scan_time,
            "options": self.options.to_dict(),
            "summary": self.summary.to_dict(),
            "status": self.status,
            "error_message": self.error_message,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScanHistoryEntry":
        return cls(
            task_id=data["task_id"],
            scan_time=data["scan_time"],
            options=ScanOptions.from_dict(data.get("options", {})),
            summary=ScanSummary.from_dict(data.get("summary", {})),
            status=data.get("status", "completed"),
            error_message=data.get("error_message", ""),
        )


@dataclass
class ScanResult:
    """完整扫描结果（包含重复组列表）"""

    task_id: str
    scan_time: str
    options: ScanOptions
    summary: ScanSummary
    groups: List[DuplicateGroup] = field(default_factory=list)
    status: str = "completed"
    error_message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "scan_time": self.scan_time,
            "options": self.options.to_dict(),
            "summary": self.summary.to_dict(),
            "groups": [g.to_dict() for g in self.groups],
            "status": self.status,
            "error_message": self.error_message,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScanResult":
        groups = [DuplicateGroup.from_dict(g) if isinstance(g, dict) else g for g in data.get("groups", [])]
        return cls(
            task_id=data["task_id"],
            scan_time=data["scan_time"],
            options=ScanOptions.from_dict(data.get("options", {})),
            summary=ScanSummary.from_dict(data.get("summary", {})),
            groups=groups,
            status=data.get("status", "completed"),
            error_message=data.get("error_message", ""),
        )

    def to_history_entry(self) -> ScanHistoryEntry:
        """转换为历史记录条目（不含重复组详情）"""
        return ScanHistoryEntry(
            task_id=self.task_id,
            scan_time=self.scan_time,
            options=self.options,
            summary=self.summary,
            status=self.status,
            error_message=self.error_message,
        )


class ScanStoreError(Exception):
    """扫描结果存储错误"""

    pass


class ScanStore:
    """扫描结果存储

    使用 SQLite 存储扫描结果，支持保存、加载、列表、删除和自动清理。

    Validates: Requirements 19.1, 19.2, 19.3, 19.4, 19.5, 19.6
    """

    def __init__(
        self,
        db_path: Optional[str] = None,
        retention_days: int = HISTORY_RETENTION_DAYS,
    ) -> None:
        """初始化扫描结果存储

        Args:
            db_path: 数据库文件路径，默认为 data/dedup/scan_history.db
            retention_days: 历史记录保留天数，默认 90 天
        """
        # Special case for SQLite in-memory DBs: ":memory:" creates a brand-new
        # database for each connection, and the DB is destroyed when the last
        # connection closes.
        #
        # This store intentionally opens a fresh connection per operation (to
        # avoid cross-event-loop issues in property tests), so we map in-memory
        # requests to a temporary on-disk DB to keep save()/load() consistent.
        if (db_path or "") == ":memory:":
            self._db_path = str(Path("/tmp") / f"scanstore_{id(self)}.db")
            self._db_is_uri = False
        else:
            self._db_path = db_path or _default_db_path()
            self._db_is_uri = False
        self._retention_days = retention_days
        # NOTE: Do NOT cache asyncio.Lock / aiosqlite.Connection / async pools here.
        # Property tests create fresh event loops repeatedly; caching loop-bound
        # objects causes "attached to a different loop" errors and flaky failures.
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
        conn = await aiosqlite.connect(self._db_path, uri=self._db_is_uri)
        conn.row_factory = aiosqlite.Row
        await self._init_schema(conn)
        return conn

    async def _init_schema(self, conn: Any) -> None:
        """初始化数据库表结构"""

        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS scan_results (
                task_id TEXT PRIMARY KEY,
                scan_time TEXT NOT NULL,
                options_json TEXT NOT NULL,
                summary_json TEXT NOT NULL,
                groups_json TEXT NOT NULL,
                status TEXT NOT NULL,
                error_message TEXT,
                duplicate_groups INTEGER NOT NULL DEFAULT 0,
                reclaimable_size INTEGER NOT NULL DEFAULT 0
            )
        """
        )

        await self._ensure_summary_query_columns(conn)

        # 创建索引
        await conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_scan_time ON scan_results(scan_time)
        """
        )
        await conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_status ON scan_results(status)
        """
        )
        await conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_scan_results_cleanup_filters
            ON scan_results(status, duplicate_groups, reclaimable_size, scan_time DESC)
        """
        )
        await ensure_dedup_index_schema(conn)

        await conn.commit()

    async def _ensure_summary_query_columns(self, conn: Any) -> None:
        """为关键查询字段补齐显式列，并在升级旧库时执行回填。"""
        cursor = await conn.execute("PRAGMA table_info(scan_results)")
        rows = await cursor.fetchall()
        existing_columns = {str((row["name"] if hasattr(row, "keys") else row[1]) or "").strip() for row in rows}

        added = False
        if "duplicate_groups" not in existing_columns:
            await conn.execute("ALTER TABLE scan_results ADD COLUMN duplicate_groups INTEGER NOT NULL DEFAULT 0")
            added = True
        if "reclaimable_size" not in existing_columns:
            await conn.execute("ALTER TABLE scan_results ADD COLUMN reclaimable_size INTEGER NOT NULL DEFAULT 0")
            added = True

        if added:
            await self._backfill_summary_query_columns(conn)
            return

        cursor = await conn.execute(
            """
            SELECT COUNT(*) AS missing_count
            FROM scan_results
            WHERE duplicate_groups IS NULL OR reclaimable_size IS NULL
            """
        )
        row = await cursor.fetchone()
        if int((row["missing_count"] if hasattr(row, "keys") else row[0]) or 0) > 0:
            await self._backfill_summary_query_columns(conn)

    async def _backfill_summary_query_columns(self, conn: Any) -> None:
        """从 summary_json 回填显式列，避免历史记录继续依赖 JSON 扫描。"""
        cursor = await conn.execute("SELECT task_id, summary_json FROM scan_results")
        rows = await cursor.fetchall()
        updates: list[tuple[int, int, str]] = []
        for row in rows:
            raw_summary = row["summary_json"] if hasattr(row, "keys") else row[1]
            try:
                payload = json.loads(raw_summary or "{}")
            except json.JSONDecodeError:
                payload = {}
            summary = ScanSummary.from_dict(payload if isinstance(payload, dict) else {})
            updates.append(
                (
                    int(summary.duplicate_groups or 0),
                    int(summary.reclaimable_size or 0),
                    str(row["task_id"] if hasattr(row, "keys") else row[0]),
                )
            )

        if not updates:
            return

        await conn.executemany(
            """
            UPDATE scan_results
            SET duplicate_groups = ?, reclaimable_size = ?
            WHERE task_id = ?
            """,
            updates,
        )
        biz.detail(
            "ℹ️ scan_results 显式摘要列回填命中：已从兼容快照补齐查询真相列。",
            事件="scan_results_summary_columns_backfilled",
            rows_updated=len(updates),
        )

    async def save(self, result: ScanResult) -> ScanResult:
        """保存扫描结果

        Args:
            result: 扫描结果

        Returns:
            保存的扫描结果

        Validates: Requirement 19.1
        """
        conn = await self._get_connection()
        try:
            options_json = json.dumps(result.options.to_dict(), ensure_ascii=False)
            summary_json = json.dumps(result.summary.to_dict(), ensure_ascii=False)
            groups_json = json.dumps(
                [g.to_dict() for g in result.groups],
                ensure_ascii=False,
            )

            # 使用 INSERT OR REPLACE 支持更新
            await conn.execute(
                """
                INSERT OR REPLACE INTO scan_results
                (
                    task_id,
                    scan_time,
                    options_json,
                    summary_json,
                    groups_json,
                    status,
                    error_message,
                    duplicate_groups,
                    reclaimable_size
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.task_id,
                    result.scan_time,
                    options_json,
                    summary_json,
                    groups_json,
                    result.status,
                    result.error_message or None,
                    int(result.summary.duplicate_groups or 0),
                    int(result.summary.reclaimable_size or 0),
                ),
            )
            await conn.commit()

            biz.ok(
                "✅ 扫描结果已保存",
                事件="scan_result_saved",
                任务ID=result.task_id,
                分组数量=len(result.groups),
            )

            return result

        finally:
            await close_aiosqlite_connection(conn)

    async def load(self, task_id: str) -> Optional[ScanResult]:
        """加载扫描结果

        Args:
            task_id: 任务 ID

        Returns:
            扫描结果，不存在返回 None

        Validates: Requirement 19.3
        """
        conn = await self._get_connection()
        try:
            cursor = await conn.execute(
                "SELECT * FROM scan_results WHERE task_id = ?",
                (task_id,),
            )
            row = await cursor.fetchone()

            if row is None:
                return None

            return self._row_to_result(row)

        finally:
            await close_aiosqlite_connection(conn)

    def _row_to_result(self, row: Any) -> ScanResult:
        """将数据库行转换为 ScanResult"""
        options = ScanOptions.from_dict(json.loads(row["options_json"]))
        summary = ScanSummary.from_dict(json.loads(row["summary_json"]))
        groups = [DuplicateGroup.from_dict(g) for g in json.loads(row["groups_json"])]

        return ScanResult(
            task_id=row["task_id"],
            scan_time=row["scan_time"],
            options=options,
            summary=summary,
            groups=groups,
            status=row["status"],
            error_message=row["error_message"] or "",
        )

    async def list_history(
        self,
        page: int = 1,
        page_size: int = 20,
        status: Optional[str] = None,
    ) -> Tuple[List[ScanHistoryEntry], int]:
        """获取历史扫描记录列表

        Args:
            page: 页码（从 1 开始）
            page_size: 每页数量
            status: 状态筛选

        Returns:
            (历史记录列表, 总数)

        Validates: Requirement 19.2
        """
        conn = await self._get_connection()
        try:
            # 构建查询条件
            conditions = []
            params = []

            if status:
                conditions.append("status = ?")
                params.append(status)

            where_clause = ""
            if conditions:
                where_clause = "WHERE " + " AND ".join(conditions)

            # 查询总数
            count_sql = f"SELECT COUNT(*) FROM scan_results {where_clause}"
            cursor = await conn.execute(count_sql, params)
            total = (await cursor.fetchone())[0]

            # 查询数据（不包含 groups_json 以提高性能），在 Python 层按 UTC 归一化时间排序，
            # 避免不同 ISO offset 字符串用 SQL 字典序排序时出现真实时间错序。
            data_sql = f"""
                SELECT task_id, scan_time, options_json, summary_json, status, error_message
                FROM scan_results
                {where_clause}
            """
            cursor = await conn.execute(data_sql, params)
            rows = await cursor.fetchall()

            entries = []
            for row in rows:
                entry = ScanHistoryEntry(
                    task_id=row["task_id"],
                    scan_time=row["scan_time"],
                    options=ScanOptions.from_dict(json.loads(row["options_json"])),
                    summary=ScanSummary.from_dict(json.loads(row["summary_json"])),
                    status=row["status"],
                    error_message=row["error_message"] or "",
                )
                entries.append(entry)

            entries.sort(key=lambda entry: (_scan_time_sort_key(entry.scan_time), entry.task_id), reverse=True)
            offset = (page - 1) * page_size
            return entries[offset : offset + page_size], total

        finally:
            await close_aiosqlite_connection(conn)

    async def delete(self, task_id: str) -> bool:
        """删除扫描记录

        Args:
            task_id: 任务 ID

        Returns:
            是否删除成功

        Validates: Requirement 19.4
        """
        conn = await self._get_connection()
        try:
            cursor = await conn.execute(
                "DELETE FROM scan_results WHERE task_id = ?",
                (task_id,),
            )
            deleted = cursor.rowcount > 0
            await conn.commit()

            if deleted:
                biz.ok("✅ 扫描结果已删除", 事件="scan_result_deleted", 任务ID=task_id)

            return deleted

        finally:
            await close_aiosqlite_connection(conn)

    async def cleanup_old_records(self, days: Optional[int] = None) -> int:
        """清理旧记录

        Args:
            days: 保留天数，默认使用初始化时的配置

        Returns:
            删除的记录数

        Validates: Requirement 19.6
        """
        if days is None:
            days = self._retention_days
        conn = await self._get_connection()
        try:
            cutoff_date = datetime.now(timezone.utc) - timedelta(days=days)
            cutoff_utc = cutoff_date.astimezone(timezone.utc).replace(tzinfo=None)

            cursor = await conn.execute("SELECT task_id, scan_time FROM scan_results")
            rows = await cursor.fetchall()
            delete_ids = [row["task_id"] for row in rows if _scan_time_sort_key(row["scan_time"]) < cutoff_utc]
            deleted = 0
            if delete_ids:
                await conn.executemany(
                    "DELETE FROM scan_results WHERE task_id = ?",
                    [(task_id,) for task_id in delete_ids],
                )
                deleted = len(delete_ids)
            await conn.commit()

            if deleted > 0:
                biz.ok(
                    "✅ 扫描历史已清理",
                    事件="scan_history_cleaned",
                    删除数量=deleted,
                    保留天数=days,
                )

            return deleted

        finally:
            await close_aiosqlite_connection(conn)

    async def get_stats(self) -> Dict[str, Any]:
        """获取扫描历史统计

        Returns:
            统计信息
        """
        conn = await self._get_connection()
        try:
            # 总数
            cursor = await conn.execute("SELECT COUNT(*) FROM scan_results")
            total = (await cursor.fetchone())[0]

            # 按状态统计
            cursor = await conn.execute(
                """
                SELECT status, COUNT(*) as count
                FROM scan_results
                GROUP BY status
            """
            )
            by_status = {row["status"]: row["count"] for row in await cursor.fetchall()}

            # 最近一次扫描：在 Python 层按 UTC 归一化时间排序，
            # 避免不同 ISO offset 字符串用 SQL 字典序排序时出现真实时间错序。
            cursor = await conn.execute(
                """
                SELECT task_id, scan_time, status
                FROM scan_results
                """
            )
            rows = await cursor.fetchall()
            latest = None
            if rows:
                row = max(rows, key=lambda item: (_scan_time_sort_key(item["scan_time"]), item["task_id"]))
                latest = {
                    "task_id": row["task_id"],
                    "scan_time": row["scan_time"],
                    "status": row["status"],
                }

            # 总可释放空间
            cursor = await conn.execute(
                """
                SELECT SUM(reclaimable_size) as total
                FROM scan_results
                WHERE status = 'completed'
            """
            )
            row = await cursor.fetchone()
            total_reclaimable = row["total"] or 0

            return {
                "total": total,
                "by_status": by_status,
                "latest": latest,
                "total_reclaimable_size": total_reclaimable,
            }

        finally:
            await close_aiosqlite_connection(conn)

    async def exists(self, task_id: str) -> bool:
        """检查扫描记录是否存在

        Args:
            task_id: 任务 ID

        Returns:
            是否存在
        """
        conn = await self._get_connection()
        try:
            cursor = await conn.execute(
                "SELECT 1 FROM scan_results WHERE task_id = ? LIMIT 1",
                (task_id,),
            )
            return (await cursor.fetchone()) is not None

        finally:
            await close_aiosqlite_connection(conn)

    async def load_for_cleanup(self, task_id: str) -> Optional[ScanResult]:
        """加载历史扫描结果用于继续清理

        与 load() 相同，但会验证结果状态并记录日志。

        Args:
            task_id: 任务 ID

        Returns:
            扫描结果，不存在或状态不正确返回 None

        Validates: Requirement 28.1
        """
        result = await self.load(task_id)

        if result is None:
            biz.warn(
                "⚠️ 清理跳过：未找到扫描结果，已返回空结果。建议：请先完成一次扫描后再发起清理。",
                事件="scan_result_not_found_for_cleanup",
                任务ID=task_id,
            )
            return None

        if result.status != "completed":
            biz.warn(
                "⚠️ 清理跳过：扫描结果尚未完成，当前不会执行清理。建议：请等待扫描完成后重试。",
                事件="scan_result_not_completed_for_cleanup",
                任务ID=task_id,
                当前状态=result.status,
            )
            return None

        if not result.groups:
            biz.warn(
                "⚠️ 清理跳过：扫描结果无分组信息，本次无需执行清理。建议：请刷新扫描结果确认是否存在重复项。",
                事件="scan_result_no_groups_for_cleanup",
                任务ID=task_id,
            )
            return None

        biz.detail(
            "ℹ️ 已加载待清理扫描结果",
            事件="scan_result_loaded_for_cleanup",
            任务ID=task_id,
            分组数量=len(result.groups),
            可回收大小=result.summary.reclaimable_size,
        )

        return result

    async def get_cleanable_results(
        self,
        min_groups: int = 1,
        min_reclaimable_size: int = 0,
    ) -> List[ScanHistoryEntry]:
        """获取可用于清理的历史扫描结果列表

        Args:
            min_groups: 最小重复组数量
            min_reclaimable_size: 最小可释放空间（字节）

        Returns:
            可清理的历史记录列表

        Validates: Requirement 28.1
        """
        conn = await self._get_connection()
        try:
            cursor = await conn.execute(
                """
                SELECT task_id, scan_time, options_json, duplicate_groups, reclaimable_size, status, error_message
                FROM scan_results
                WHERE status = 'completed'
                  AND duplicate_groups >= ?
                  AND reclaimable_size >= ?
                ORDER BY scan_time DESC
                """,
                (min_groups, min_reclaimable_size),
            )
            rows = await cursor.fetchall()

            entries = []
            for row in rows:
                entry = ScanHistoryEntry(
                    task_id=row["task_id"],
                    scan_time=row["scan_time"],
                    options=ScanOptions.from_dict(json.loads(row["options_json"])),
                    summary=ScanSummary(
                        duplicate_groups=int(row["duplicate_groups"] or 0),
                        reclaimable_size=int(row["reclaimable_size"] or 0),
                    ),
                    status=row["status"],
                    error_message=row["error_message"] or "",
                )
                entries.append(entry)

            entries.sort(key=lambda entry: (_scan_time_sort_key(entry.scan_time), entry.task_id), reverse=True)
            return entries

        finally:
            await close_aiosqlite_connection(conn)

    def close(self) -> None:
        """关闭存储。

        当前实现每次操作独立连接，因此通常无需显式关闭。
        该方法为同步形式以便在测试中直接调用而不产生 "coroutine was never awaited" 警告。
        """
        return

    async def aclose(self) -> None:
        """Async-compatible close alias."""
        self.close()


# 全局单例
_scanstore: Optional[ScanStore] = None


def get_scan_store(db_path: Optional[str] = None) -> ScanStore:
    """获取全局 ScanStore 单例"""
    global _scanstore
    if _scanstore is None:
        _scanstore = ScanStore(db_path)
    return _scanstore


def reset_scan_store() -> None:
    """重置单例（仅用于测试）"""
    global _scanstore
    _scanstore = None
