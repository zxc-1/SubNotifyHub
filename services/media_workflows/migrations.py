"""Explicit, checksummed migrations for the independent media workflow database."""

import asyncio
import hashlib
import os
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.migrations import MigrationReport
from integrations.media_workflows.sqlite_readonly import read_snapshot
from services.media_workflows.config import MediaConfig

SQL_DIR = Path(__file__).with_name("sql")
SCRIPTS = (
    "001_core.sql",
    "002_library_strm.sql",
    "003_analysis_organization.sql",
    "004_subscriptions_delivery.sql",
    "005_telegram_command_tasks.sql",
    "006_cloud_accounts.sql",
    "007_automation_tasks.sql",
    "008_subscription_lifecycle.sql",
    "009_share_playback.sql",
    "010_emby_servers.sql",
    "011_cloud_account_defaults.sql",
    "012_rename_history.sql",
    "013_strm_task_groups.sql",
    "014_emby_item_observations.sql",
    "015_media_maintenance.sql",
    "016_emby_proxy_instances.sql",
    "017_life_monitor.sql",
    "018_single_source.sql",
    "019_subscription_artwork.sql",
)


def _mismatch(message: str) -> MediaWorkflowError:
    return MediaWorkflowError("MEDIA_SCHEMA_MISMATCH", message)


def _required() -> MediaWorkflowError:
    return MediaWorkflowError("MEDIA_SCHEMA_REQUIRED", "请先为独立媒体工作流库执行显式迁移")


def _scripts() -> list[tuple[str, str]]:
    result = []
    for name in SCRIPTS:
        raw = (SQL_DIR / name).read_bytes()
        result.append((hashlib.sha256(raw).hexdigest(), raw.decode("utf-8")))
    return result


def _schema_objects(conn: sqlite3.Connection) -> list[tuple[str, str, str, str]]:
    return conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' ORDER BY type, name").fetchall()


def _version(conn: sqlite3.Connection, scripts: list[tuple[str, str]], *, migrating: bool) -> int:
    actual = _schema_objects(conn)
    if not any(kind == "table" and name == "mw_schema_versions" for kind, name, _, _ in actual):
        if migrating and actual:
            raise _mismatch("目标文件已包含其他数据库表")
        if migrating:
            return 0
        raise _required()
    try:
        rows = conn.execute("SELECT version, checksum FROM mw_schema_versions ORDER BY version").fetchall()
    except sqlite3.DatabaseError as exc:
        raise _mismatch("迁移版本表结构不匹配") from exc
    applied = scripts[: len(rows)]
    if not rows or rows != [(i, checksum) for i, (checksum, _) in enumerate(applied, 1)]:
        raise _mismatch("迁移版本或校验和不匹配")
    # SQLite records the canonical CREATE statements. Use the same SQLite
    # parser for the applied scripts so object names alone cannot mask drift.
    with closing(sqlite3.connect(":memory:")) as expected:
        for _, sql in applied:
            expected.executescript(sql)
        if actual != _schema_objects(expected):
            raise _mismatch("已登记的迁移与实际数据库结构不匹配")
    return len(rows)


def recorded_version(path: Path) -> int:
    """How many of the known migrations a database file has applied; 0 for an empty file.

    Rows this code does not know, changed checksums and schema drift raise MEDIA_SCHEMA_MISMATCH, as in check and apply.
    """
    scripts = _scripts()
    try:
        return read_snapshot(Path(path), lambda conn: _version(conn, scripts, migrating=True))
    except (OSError, sqlite3.DatabaseError) as exc:
        raise _mismatch("无法读取媒体数据库结构") from exc


def _validate(conn: sqlite3.Connection, scripts: list[tuple[str, str]]) -> None:
    if _version(conn, scripts, migrating=False) != len(scripts):
        raise _required()
    _validate_data(conn)


def _validate_data(conn: sqlite3.Connection) -> None:
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise _mismatch("媒体数据库外键校验失败")
    if conn.execute("SELECT 1 FROM mw_runtime_control WHERE singleton=1").fetchone() is None:
        raise _mismatch("媒体运行时标识缺失")


def _check(path: Path) -> MigrationReport:
    if not path.is_file():
        raise _required()
    scripts = _scripts()
    try:
        read_snapshot(path, lambda conn: _validate(conn, scripts))
    except (OSError, sqlite3.DatabaseError) as exc:
        raise _mismatch("无法读取媒体数据库结构") from exc
    return MigrationReport(applied=(), current_version=len(scripts))


async def check_schema(path: Path) -> MigrationReport:
    return await asyncio.to_thread(_check, Path(path))


def _run_script(conn: sqlite3.Connection, script: str) -> None:
    # executescript() commits its caller's transaction before processing the DDL.
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            conn.execute(statement)
            statement = ""
    if statement.strip():
        raise ValueError("incomplete media migration statement")


def _enable_wal(conn: sqlite3.Connection) -> None:
    deadline = time.monotonic() + 5.0
    while True:
        try:
            if conn.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",):
                return
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY:
                raise
        # SQLite may return BUSY immediately during the initial mode change
        # while another process owns a read/write lock in the old mode.
        if time.monotonic() >= deadline:
            raise sqlite3.OperationalError("could not enable the media database WAL mode")
        time.sleep(0.025)


def _apply(path: Path) -> MigrationReport:
    scripts = _scripts()
    path.parent.mkdir(parents=True, exist_ok=True)
    applied = []
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        # Parent-table replacement must keep references to the original table name.
        # This connection validates all foreign keys before committing each complete schema.
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("PRAGMA busy_timeout=5000")
        while True:
            conn.execute("BEGIN IMMEDIATE")
            try:
                version = _version(conn, scripts, migrating=True)
                if version == len(scripts):
                    _validate_data(conn)
                    conn.commit()
                    break
                checksum, script = scripts[version]
                _run_script(conn, script)
                now = time.time_ns() // 1_000_000
                if version == 0:
                    conn.execute("INSERT INTO mw_config_versions VALUES (1, ?, 'system', ?)", (MediaConfig().model_dump_json(), now))
                    conn.execute("INSERT INTO mw_runtime_control(singleton,runtime_instance_id,active_config_revision) VALUES(1,?,1)", (uuid4().hex,))
                version += 1
                if version >= 4:
                    _validate_data(conn)
                conn.execute("INSERT INTO mw_schema_versions VALUES (?,?,?)", (version, checksum, now))
                conn.commit()
                applied.append(version)
            except BaseException:
                conn.rollback()
                raise
        conn.execute("PRAGMA foreign_keys=ON")
        _enable_wal(conn)
    return MigrationReport(applied=tuple(applied), current_version=len(scripts))


async def apply_migrations(path: Path) -> MigrationReport:
    return await asyncio.to_thread(_apply, Path(path))


def _backup_version(conn: sqlite3.Connection, scripts: list[tuple[str, str]]) -> int:
    # Any version this code knows: the database to back up before an upgrade is, by definition, behind it.
    version = _version(conn, scripts, migrating=False)
    if version >= 4:
        _validate_data(conn)
    return version


def backup_database(path: Path, output: Path) -> None:
    """Publish a consistent SQLite backup without replacing an existing file; any known migration version is accepted."""
    if not path.is_file():
        raise _required()
    scripts = _scripts()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".media-backup-") as temp:
        staged = Path(temp) / "backup.db"

        def backup_snapshot(src: sqlite3.Connection) -> int:
            version = _backup_version(src, scripts)
            with closing(sqlite3.connect(staged)) as dest:
                src.backup(dest)
                dest.execute("PRAGMA journal_mode=DELETE")
            return version

        try:
            version = read_snapshot(path, backup_snapshot)
            copied = read_snapshot(staged, lambda conn: _backup_version(conn, scripts))
        except (OSError, sqlite3.DatabaseError) as exc:
            raise _mismatch("无法备份媒体数据库结构") from exc
        if copied != version:
            raise _mismatch("备份出来的媒体数据库版本和原库不一致")
        staged.chmod(0o600)
        os.link(staged, output)
