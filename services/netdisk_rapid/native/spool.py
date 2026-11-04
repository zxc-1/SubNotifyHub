from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Callable

from services.netdisk_rapid.errors import NetdiskRapidError

from .content import ContentHandle

_TASK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_OPEN_WRITE_FLAGS = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
_OPEN_READ_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)


@dataclass(frozen=True, slots=True)
class SpoolReady:
    path: Path
    size: int
    sha1: str
    supports_range: bool = True

    async def read_range(self, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0 or offset + length > self.size:
            raise NetdiskRapidError("SOURCE_RANGE_LENGTH_MISMATCH", "spool range is outside ready content")
        with self.open_file() as stream:
            stream.seek(offset)
            data = stream.read(length)
        if len(data) != length:
            raise NetdiskRapidError("SOURCE_RANGE_LENGTH_MISMATCH", "spool range length mismatch")
        return data

    async def iter_bytes(self, offset: int = 0):
        if offset < 0 or offset > self.size:
            raise NetdiskRapidError("SOURCE_RANGE_LENGTH_MISMATCH", "spool offset is outside ready content")
        with self.open_file() as stream:
            stream.seek(offset)
            while chunk := stream.read(1024 * 1024):
                yield chunk

    def open_file(self) -> BinaryIO:
        try:
            descriptor = os.open(self.path, _OPEN_READ_FLAGS)
        except OSError as exc:
            raise NetdiskRapidError("SPOOL_PATH_UNSAFE", "spool ready path cannot be opened safely") from exc
        opened = os.fdopen(descriptor, "rb")
        info = os.fstat(opened.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != self.size:
            opened.close()
            raise NetdiskRapidError("SPOOL_READY_INVALID", "spool ready file changed after validation")
        return opened


class SpoolStore:
    def __init__(
        self,
        root: str | os.PathLike[str],
        *,
        max_bytes: int,
        min_free_bytes: int,
        disk_usage: Callable[[str | os.PathLike[str]], Any] = shutil.disk_usage,
    ) -> None:
        self.root = Path(root)
        self.max_bytes = _non_negative_int(max_bytes, "spool max bytes")
        self.min_free_bytes = _non_negative_int(min_free_bytes, "spool minimum free bytes")
        self._disk_usage = disk_usage
        self._reservations: dict[Path, int] = {}

    async def materialize(self, task_id: str, source: ContentHandle, expected_size: int) -> SpoolReady:
        task_dir, part_path, ready_path, metadata_path = self._paths(task_id)
        self._ensure_root()
        self._ensure_directory(task_dir)
        reusable = self._load_ready(ready_path, metadata_path, required=False)
        if reusable is not None:
            if expected_size >= 0 and reusable.size != expected_size:
                raise NetdiskRapidError("SPOOL_SIZE_MISMATCH", "ready spool size does not match expected spool size")
            return reusable
        self._discard_partial(part_path)
        self._reject_existing(metadata_path.with_suffix(".json.part"))
        source_size = getattr(source, "size", -1)
        _validate_materialization_sizes(source_size, expected_size)
        self._reserve(part_path, max(0, expected_size))

        written = 0
        digest = hashlib.sha1()
        ready_created = False
        try:
            descriptor = os.open(part_path, _OPEN_WRITE_FLAGS, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                os.chmod(part_path, 0o600, follow_symlinks=False)
                async for chunk in source.iter_bytes(0):
                    if not isinstance(chunk, bytes | bytearray | memoryview):
                        raise NetdiskRapidError("NATIVE_CONTENT_INVALID", "native content yielded a non-byte chunk")
                    data = bytes(chunk)
                    if not data:
                        continue
                    if expected_size >= 0 and written + len(data) > expected_size:
                        raise NetdiskRapidError("SPOOL_SIZE_MISMATCH", "source exceeded expected spool size")
                    if written + len(data) > self._reservations[part_path]:
                        self._reserve(part_path, written + len(data))
                    self._ensure_capacity(0, len(data))
                    stream.write(data)
                    digest.update(data)
                    written += len(data)
                if expected_size >= 0 and written != expected_size:
                    raise NetdiskRapidError("SPOOL_SIZE_MISMATCH", "source ended before expected spool size")
                stream.flush()
                os.fsync(stream.fileno())
            self._reject_existing(ready_path)
            os.replace(part_path, ready_path)
            ready_created = True
            os.chmod(ready_path, 0o600, follow_symlinks=False)
            sha1 = digest.hexdigest().upper()
            self._write_metadata(metadata_path, size=written, sha1=sha1)
            self._fsync_directory(task_dir)
            return SpoolReady(ready_path, written, sha1)
        except BaseException:
            self._unlink_regular(part_path, missing_ok=True)
            self._unlink_regular(metadata_path.with_suffix(".json.part"), missing_ok=True)
            if ready_created and not metadata_path.exists():
                self._unlink_regular(ready_path, missing_ok=True)
            raise
        finally:
            self._reservations.pop(part_path, None)

    async def open_ready(self, task_id: str) -> BinaryIO:
        _task_dir, _part_path, ready_path, metadata_path = self._paths(task_id)
        ready = self._load_ready(ready_path, metadata_path, required=True)
        descriptor = os.open(ready.path, _OPEN_READ_FLAGS)
        opened = os.fdopen(descriptor, "rb")
        actual = os.fstat(opened.fileno())
        if not stat.S_ISREG(actual.st_mode) or actual.st_size != ready.size:
            opened.close()
            raise NetdiskRapidError("SPOOL_READY_INVALID", "spool ready file changed after validation")
        return opened

    async def load_ready(self, task_id: str) -> SpoolReady:
        _task_dir, _part_path, ready_path, metadata_path = self._paths(task_id)
        return self._load_ready(ready_path, metadata_path, required=True)

    async def cleanup(self, task_id: str) -> None:
        task_dir, part_path, ready_path, metadata_path = self._paths(task_id)
        if not task_dir.exists() and not task_dir.is_symlink():
            return
        self._require_directory(task_dir)
        expected = {part_path.name, ready_path.name, metadata_path.name, metadata_path.with_suffix(".json.part").name}
        actual = {entry.name for entry in os.scandir(task_dir)}
        if actual - expected:
            raise NetdiskRapidError("SPOOL_PATH_UNSAFE", "spool task directory contains unexpected entries")
        for path in (part_path, ready_path, metadata_path, metadata_path.with_suffix(".json.part")):
            self._unlink_regular(path, missing_ok=True)
        task_dir.rmdir()

    def _paths(self, task_id: str) -> tuple[Path, Path, Path, Path]:
        normalized = str(task_id or "").strip()
        if normalized in {".", ".."} or _TASK_ID.fullmatch(normalized) is None:
            raise NetdiskRapidError("SPOOL_TASK_ID_INVALID", "spool task id is invalid")
        task_dir = self.root / normalized
        return (
            task_dir,
            task_dir / f"{normalized}.part",
            task_dir / f"{normalized}.ready",
            task_dir / f"{normalized}.json",
        )

    def _ensure_root(self) -> None:
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        self._require_directory(self.root)
        os.chmod(self.root, 0o700, follow_symlinks=False)

    def _ensure_directory(self, path: Path) -> None:
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            self._require_directory(path)
        os.chmod(path, 0o700, follow_symlinks=False)

    def _require_directory(self, path: Path) -> None:
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError as exc:
            raise NetdiskRapidError("SPOOL_PATH_UNSAFE", "spool directory is unavailable") from exc
        if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
            raise NetdiskRapidError("SPOOL_PATH_UNSAFE", "spool path is not a private directory")

    def _discard_partial(self, path: Path) -> None:
        self._unlink_regular(path, missing_ok=True)

    def _reject_existing(self, path: Path) -> None:
        try:
            path.lstat()
        except FileNotFoundError:
            return
        raise NetdiskRapidError("SPOOL_PATH_UNSAFE", "spool path is already occupied")

    def _unlink_regular(self, path: Path, *, missing_ok: bool) -> None:
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            if missing_ok:
                return
            raise
        if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
            raise NetdiskRapidError("SPOOL_PATH_UNSAFE", "spool path is not a regular file")
        path.unlink()

    def _ensure_capacity(self, existing_bytes: int, additional_bytes: int) -> None:
        if existing_bytes + additional_bytes > self.max_bytes:
            raise NetdiskRapidError("SPOOL_QUOTA_EXCEEDED", "spool byte quota would be exceeded")
        free = int(self._disk_usage(self.root).free)
        if free - self.min_free_bytes < additional_bytes:
            raise NetdiskRapidError("SPOOL_DISK_SPACE_LOW", "spool minimum free space would be violated")

    def _reserve(self, path: Path, total_bytes: int) -> None:
        usage = self._usage_bytes()
        outstanding = 0
        for active_path, reserved in self._reservations.items():
            persisted = active_path.stat().st_size if active_path.exists() else 0
            outstanding += max(0, reserved - persisted)
        additional = max(0, total_bytes - self._reservations.get(path, 0))
        self._ensure_capacity(usage + outstanding, additional)
        free = int(self._disk_usage(self.root).free)
        if free - self.min_free_bytes < outstanding + additional:
            raise NetdiskRapidError("SPOOL_DISK_SPACE_LOW", "spool minimum free space would be violated")
        self._reservations[path] = total_bytes

    def _usage_bytes(self) -> int:
        total = 0
        for directory, directories, files in os.walk(self.root, followlinks=False):
            for name in directories:
                path = Path(directory) / name
                mode = path.lstat().st_mode
                if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
                    raise NetdiskRapidError("SPOOL_PATH_UNSAFE", "spool contains an unsafe directory")
            for name in files:
                path = Path(directory) / name
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                    raise NetdiskRapidError("SPOOL_PATH_UNSAFE", "spool contains an unsafe file")
                total += info.st_size
        return total

    def _write_metadata(self, path: Path, *, size: int, sha1: str) -> None:
        temporary = path.with_suffix(".json.part")
        descriptor = os.open(temporary, _OPEN_WRITE_FLAGS, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump({"size": size, "sha1": sha1}, stream, separators=(",", ":"), sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600, follow_symlinks=False)

    def _load_ready(self, ready_path: Path, metadata_path: Path, *, required: bool) -> SpoolReady | None:
        ready_exists = ready_path.exists() or ready_path.is_symlink()
        metadata_exists = metadata_path.exists() or metadata_path.is_symlink()
        if not ready_exists and not metadata_exists and not required:
            return None
        if not ready_exists or not metadata_exists:
            raise NetdiskRapidError("SPOOL_READY_INVALID", "spool ready checkpoint is incomplete")
        ready_info = ready_path.lstat()
        metadata_info = metadata_path.lstat()
        if not stat.S_ISREG(ready_info.st_mode) or not stat.S_ISREG(metadata_info.st_mode):
            raise NetdiskRapidError("SPOOL_PATH_UNSAFE", "spool ready checkpoint is unsafe")
        try:
            descriptor = os.open(metadata_path, _OPEN_READ_FLAGS)
            with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise NetdiskRapidError("SPOOL_PATH_UNSAFE", "spool ready metadata is unsafe")
                payload = json.load(stream)
            expected_size = int(payload["size"])
            expected_sha1 = str(payload["sha1"]).upper()
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise NetdiskRapidError("SPOOL_READY_INVALID", "spool ready metadata is invalid") from exc
        if expected_size < 0 or ready_info.st_size != expected_size or len(expected_sha1) != 40:
            raise NetdiskRapidError("SPOOL_READY_INVALID", "spool ready checkpoint does not match content")
        digest = hashlib.sha1()
        descriptor = os.open(ready_path, _OPEN_READ_FLAGS)
        with os.fdopen(descriptor, "rb") as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
        if digest.hexdigest().upper() != expected_sha1:
            raise NetdiskRapidError("SPOOL_READY_INVALID", "spool ready checksum does not match content")
        return SpoolReady(ready_path, expected_size, expected_sha1)

    @staticmethod
    def _fsync_directory(path: Path) -> None:
        descriptor = os.open(path, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def _non_negative_int(value: int, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"{label} must be non-negative")
    return value


def _validate_materialization_sizes(source_size: object, expected_size: int) -> None:
    if expected_size < -1 or not isinstance(expected_size, int) or isinstance(expected_size, bool):
        raise NetdiskRapidError("SPOOL_SIZE_MISMATCH", "expected spool size is invalid")
    if isinstance(source_size, int) and not isinstance(source_size, bool) and source_size >= 0 and expected_size >= 0 and source_size != expected_size:
        raise NetdiskRapidError("SPOOL_SIZE_MISMATCH", "source size does not match expected spool size")


__all__ = ["SpoolReady", "SpoolStore"]
