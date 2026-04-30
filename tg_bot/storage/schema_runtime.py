"""SQLite schema runtime orchestration for tg_bot."""

from __future__ import annotations

import sqlite3

from core.logging import get_biz_logger
from tg_bot.storage.migrations import MIGRATION_REGISTRY

from . import db as _db
from .db import _release_conn
from .schema_layout import CORE_INDEX_STATEMENTS, CORE_TABLE_STATEMENTS, PENDING_CHOICE_COLUMN_MIGRATIONS

biz = get_biz_logger(__name__)


def _can_skip_init(db_path: str) -> bool:
    if not (_db._DB_INITIALIZED and _db._DB_INITIALIZED_FOR == db_path):
        return False
    try:
        conn = _db._conn()
        try:
            row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='failed_update' LIMIT 1").fetchone()
        finally:
            _release_conn(conn)
        return bool(row)
    except sqlite3.Error as exc:
        biz.detail(
            "ℹ️ 数据库表检查失败：无法验证 failed_update 表是否存在，将执行完整初始化。"
            "可能原因：数据库文件损坏或被其他进程锁定。"
            "影响：初始化时间可能稍长，但不影响功能",
            数据库路径=db_path,
            错误=str(exc),
        )
        return False


def init_db() -> None:
    """Initialize tg_bot sqlite schema (idempotent)."""

    db_path = _db._db_path()
    if _can_skip_init(db_path):
        return
    with _db._INIT_LOCK:
        db_path = _db._db_path()
        if _db._DB_INITIALIZED and _db._DB_INITIALIZED_FOR == db_path:
            return
        conn = _db._conn()
        try:
            ensure_core_tables(conn)
            ensure_optional_columns(conn)
            ensure_migration_markers(conn)
            ensure_indexes(conn)
            conn.commit()
            _db._DB_INITIALIZED = True
            _db._DB_INITIALIZED_FOR = db_path
        finally:
            try:
                _release_conn(conn)
            except Exception as exc:
                biz.detail(
                    "ℹ️ 数据库连接释放失败：无法正常释放数据库连接回池。可能原因：连接已被其他操作关闭或连接池状态异常。影响：可能导致连接泄漏，建议重启应用",
                    数据库路径=db_path,
                    错误=str(exc),
                )


def ensure_core_tables(conn: sqlite3.Connection) -> None:
    for statement in CORE_TABLE_STATEMENTS:
        conn.execute(statement)


def ensure_indexes(conn: sqlite3.Connection) -> None:
    for statement in CORE_INDEX_STATEMENTS:
        conn.execute(statement)


def ensure_optional_columns(conn: sqlite3.Connection) -> None:
    _ensure_columns(
        conn,
        table="pending_choice",
        migrations=PENDING_CHOICE_COLUMN_MIGRATIONS,
        warn_message=(
            "⚠️ 非关键异常已忽略：ℹ️ pending_choice 列迁移已抑制：无法添加新列。"
            "可能原因：列已存在或数据库被锁定。"
            "影响：该列功能可能不可用。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        ),
        detail_message=("ℹ️ pending_choice 迁移已跳过：无法读取表结构信息。可能原因：表不存在或数据库文件损坏。影响：选择面板功能可能受限"),
    )


def ensure_migration_markers(conn: sqlite3.Connection) -> None:
    for migration_group_name, migration_group in MIGRATION_REGISTRY.items():
        for migration in migration_group:
            migration_name = getattr(migration, "__name__", repr(migration))
            try:
                migration(conn)
            except Exception as exc:
                biz.warn_once(
                    "⚠️ SQLite 迁移执行失败：已保留原始异常并中止初始化。建议：检查迁移组、迁移函数和数据库状态。",
                    key=f"tg_schema_migration:{migration_group_name}:{migration_name}",
                    迁移组=migration_group_name,
                    迁移函数=migration_name,
                    exc=exc,
                )
                raise


def _ensure_columns(
    conn: sqlite3.Connection,
    *,
    table: str,
    migrations: tuple[tuple[str, str], ...],
    warn_message: str,
    detail_message: str,
) -> None:
    try:
        cols = _table_columns(conn, table)
        for statement, column in migrations:
            if column in cols:
                continue
            try:
                conn.execute(statement)
            except Exception:
                biz.warn_once(warn_message, 列名=column)
    except Exception:
        biz.detail(detail_message)


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
