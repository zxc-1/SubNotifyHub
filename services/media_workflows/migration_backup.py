"""Matched backups of the native media database and its keyring around a migration, and putting one back.

Migrations are checksummed per version, so code older than the database refuses it: rolling an image back needs the
database and keyring.json from before the migration, together. prepare_database (the service at start, and
tools.media_workflows_migrate apply) writes one batch into backups/ beside the database before it runs pending
migrations; restore checks a batch and swaps it in. Both hold the exclusive maintenance lock while they write.
"""

import hashlib
import json
import os
import shutil
import sqlite3
import stat
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault, keyring_path
from integrations.media_workflows.sqlite_readonly import read_snapshot
from services.media_workflows import migrations
from services.media_workflows.jobs.retention import offline_maintenance_guard
from services.media_workflows.migrations import recorded_version

BACKUPS = "backups"
MANIFEST = "manifest.json"
_FORMAT = 1
_KEYRING_MODES = frozenset({0o400, 0o600})


def _mismatch(message: str) -> MediaWorkflowError:
    return MediaWorkflowError("MEDIA_SCHEMA_MISMATCH", message)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _copy_private(source: Path, target: Path, mode: int) -> None:
    """Copy a small private file without following links and give it the given permissions."""
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as handle, source.open("rb") as original:
        for chunk in iter(lambda: original.read(1024 * 1024), b""):
            handle.write(chunk)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(target, mode)


def _copy_database(source: Path, target: Path) -> None:
    def copy(connection: sqlite3.Connection) -> None:
        with closing(sqlite3.connect(target)) as dest:
            connection.backup(dest)
            dest.execute("PRAGMA journal_mode=DELETE")

    try:
        read_snapshot(source, copy)
    except sqlite3.DatabaseError as exc:
        raise _mismatch("无法备份媒体数据库") from exc
    os.chmod(target, 0o600)


def _schema_rows(path: Path) -> list[list]:
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as conn:
        return [list(row) for row in conn.execute("SELECT version, checksum FROM mw_schema_versions ORDER BY version")]


def _unique_directory(parent: Path, name: str) -> Path:
    for attempt in range(100):
        candidate = parent / (name if attempt == 0 else f"{name}-{attempt}")
        if not candidate.exists():
            return candidate
    raise MediaWorkflowError("PATH_CONFLICT", "备份目录名都被占用了")


def backup_before_migration(db_path: Path) -> Path | None:
    """With the service stopped: when migrations are pending, publish one batch (database copy, keyring, manifest).

    Returns the batch directory, or None when the file does not exist yet or is already at the latest version.
    """
    path = Path(db_path).resolve()
    if not path.is_file():
        return None
    current, target = recorded_version(path), len(migrations.SCRIPTS)
    if current == target:
        return None
    root = path.parent / BACKUPS
    root.mkdir(mode=0o700, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=root))
    try:
        batch = _unique_directory(root, f"{_stamp()}-v{current:03d}-to-v{target:03d}")
        _write_batch(path, staging, current, target)
        os.rename(staging, batch)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    _fsync_directory(root)
    return batch


@dataclass(frozen=True)
class PreparedDatabase:
    created: bool
    applied: tuple[int, ...]
    current_version: int
    backup: Path | None


def prepare_database(db_path: Path) -> PreparedDatabase | None:
    """Create the database, or back it up and run its pending migrations; None when it already has all of them.

    A current database is only read, without the exclusive lock, so a process that has it open does not block a restart.
    """
    path = Path(db_path)
    if path.is_file() and recorded_version(path) == len(migrations.SCRIPTS):
        return None
    created = not path.is_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with offline_maintenance_guard(path):
        batch = backup_before_migration(path)
        report = migrations.apply_pending(path)
    return PreparedDatabase(created=created, applied=report.applied, current_version=report.current_version, backup=batch)


def _write_batch(path: Path, staging: Path, current: int, target: int) -> None:
    copy = staging / path.name
    _copy_database(path, copy)
    if recorded_version(copy) != current:
        raise _mismatch("备份出来的媒体数据库版本和原库不一致")
    manifest = {
        "format": _FORMAT,
        "database": path.name,
        "from_version": current,
        "to_version": target,
        "schema_versions": _schema_rows(copy) if current else [],
        "database_sha256": _sha256(copy),
        "keyring": None,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    keyring = keyring_path(path)
    if keyring.is_file():
        mode = stat.S_IMODE(keyring.stat().st_mode)
        _copy_private(keyring, staging / keyring.name, mode if mode in _KEYRING_MODES else 0o600)
        manifest["keyring"] = {"sha256": _sha256(staging / keyring.name), "mode": f"{stat.S_IMODE((staging / keyring.name).stat().st_mode):04o}"}
    (staging / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _verified_batch(batch: Path) -> dict:
    """The manifest of a batch whose files match it, whose database is a known version and whose keyring covers it."""
    try:
        manifest = json.loads((batch / MANIFEST).read_text(encoding="utf-8"))
        database = batch / manifest["database"]
        keyring = manifest["keyring"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise _mismatch("备份批次缺少可读的清单") from exc
    if manifest.get("format") != _FORMAT or Path(manifest["database"]).name != manifest["database"] or not database.is_file():
        raise _mismatch("备份批次的清单格式不对或缺少数据库副本")
    if _sha256(database) != manifest["database_sha256"]:
        raise _mismatch("备份数据库和清单里的 SHA-256 不一致")
    if recorded_version(database) != manifest["from_version"]:
        raise _mismatch("备份数据库的迁移版本和清单不一致")
    if keyring is not None:
        copy = keyring_path(database)
        if not copy.is_file() or _sha256(copy) != keyring["sha256"]:
            raise _mismatch("备份密钥环和清单里的 SHA-256 不一致")
        # 密钥环要能解开备份库里每条已存凭据
        MediaSecretVault.open(database)
    return manifest


def _put_in_place(source: Path, target: Path, mode: int) -> None:
    staged = target.with_name(f".{target.name}.restore-{os.getpid()}")
    staged.unlink(missing_ok=True)
    _copy_private(source, staged, mode)
    os.replace(staged, target)


def restore_backup(db_path: Path, batch: Path) -> dict:
    """With the service stopped: swap a verified batch's database and keyring in; the replaced files move to backups/."""
    path = Path(db_path).resolve()
    batch = Path(batch).resolve()
    manifest = _verified_batch(batch)
    root = path.parent / BACKUPS
    root.mkdir(mode=0o700, exist_ok=True)
    replaced = _unique_directory(root, f"replaced-{_stamp()}")
    replaced.mkdir(mode=0o700)
    keyring = keyring_path(path)
    for current in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm"), keyring):
        if current.exists():
            os.rename(current, replaced / current.name)
    _put_in_place(batch / manifest["database"], path, 0o600)
    if manifest["keyring"] is not None:
        _put_in_place(keyring_path(batch / manifest["database"]), keyring, int(manifest["keyring"]["mode"], 8))
    _fsync_directory(path.parent)
    return {"restored_from": str(batch), "replaced": str(replaced), "version": manifest["from_version"]}
