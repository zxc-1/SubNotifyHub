"""导入写库前的整库备份：生成、校验、只留最近几份。"""

from __future__ import annotations

import asyncio
import re
import sqlite3
from pathlib import Path
from uuid import uuid4

from core.logging import get_biz_logger
from services.crawler.import_models import ImportValidationError

biz = get_biz_logger(__name__)

# 每次有写入的导入都整库备份一份（生产库约 500 MB），只留最近这几份
KEEP_IMPORT_BACKUPS = 3
_IMPORT_BACKUP_NAME = re.compile(r"backup_[0-9a-f]{32}-.+-public\.db")
_BACKUP_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")


def import_backup_dir(runtime) -> Path:
    public_db_path = Path(str(getattr(runtime.pool, "public_db_path", "") or ""))
    return Path(runtime.tmp_dir or public_db_path.parent / "imports") / "backups"


def backup_public_db(runtime, *, import_id: str) -> tuple[str, str]:
    public_db_path = Path(str(getattr(runtime.pool, "public_db_path", "") or ""))
    if not public_db_path:
        raise ImportValidationError("IMPORT_BACKUP_INVALID", "public database path is not configured")
    backup_id = f"backup_{uuid4().hex}"
    backup_name = f"{backup_id}-{import_id}-public.db"
    backup_dir = import_backup_dir(runtime)
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / backup_name
    source = sqlite3.connect(f"{public_db_path.resolve().as_uri()}?mode=ro", uri=True)
    dest = sqlite3.connect(backup_path)
    try:
        source.backup(dest)
        # 线上库是 WAL，备份会带上 WAL 头；改回 rollback 日志，备份就是单个自洽的文件，
        # 之后只读校验也不会在 backups/ 里留下 -wal / -shm
        dest.execute("PRAGMA journal_mode=DELETE")
    finally:
        dest.close()
        source.close()
    validate_backup_file(backup_path)
    return backup_id, backup_name


def validate_backup_file(path: Path) -> None:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise ImportValidationError("IMPORT_BACKUP_INVALID", "backup integrity check failed")
            fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
            if fk_rows:
                raise ImportValidationError("IMPORT_BACKUP_INVALID", "backup foreign key check failed")
            conn.execute("SELECT COUNT(*) FROM article").fetchone()
        except ImportValidationError:
            raise
        except sqlite3.DatabaseError as exc:
            raise ImportValidationError("IMPORT_BACKUP_INVALID", "backup validation failed") from exc
    finally:
        conn.close()


async def prune_old_backups(runtime, *, keep_name: str) -> None:
    """清理失败只记警告：备份和写入都已成功，不能因为删旧文件把导入报成失败。"""
    try:
        removed, failed = await asyncio.to_thread(prune_import_backups, import_backup_dir(runtime), keep=KEEP_IMPORT_BACKUPS, keep_name=keep_name)
    except OSError as exc:
        biz.warn("⚠️ 清理旧导入备份失败：导入已成功。建议：检查导入备份目录的权限和磁盘空间，必要时手动删除旧备份。", exc=exc)
        return
    if failed:
        biz.warn("⚠️ 有旧导入备份删不掉：导入已成功。建议：检查这些文件的权限，必要时手动删除。", 删不掉=failed)
    if removed:
        biz.ok(f"✅ 已清理 {len(removed)} 份旧导入备份，保留最近 {KEEP_IMPORT_BACKUPS} 份", 已删=removed)


def prune_import_backups(backup_dir: Path, *, keep: int, keep_name: str) -> tuple[list[str], list[str]]:
    """按修改时间只留最近 keep 份（keep_name 这份一定留）。只认导入备份的命名，别的文件不碰。
    删掉的备份连同 -wal / -shm / -journal 一起删；留下的备份不动它的 -wal，里面可能还有没并进主文件的页。"""
    candidates = [path for path in backup_dir.iterdir() if _IMPORT_BACKUP_NAME.fullmatch(path.name) and path.is_file()]
    candidates.sort(key=lambda path: (path.name == keep_name, path.stat().st_mtime, path.name), reverse=True)
    removed: list[str] = []
    failed: list[str] = []
    for path in candidates[keep:]:
        try:
            path.unlink(missing_ok=True)
            for suffix in _BACKUP_SIDECAR_SUFFIXES:
                Path(f"{path}{suffix}").unlink(missing_ok=True)
        except OSError:
            failed.append(path.name)
        else:
            removed.append(path.name)
    return removed, failed
