"""Safe local STRM quarantine primitives for clean plans."""

from __future__ import annotations

import errno
import hashlib
import os
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from services.dedup.models.clean_plan import FileFingerprint


class QuarantinePolicyError(Exception):
    """Raised when a path cannot be safely quarantined."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class QuarantinePreview:
    original_path: str
    quarantine_path: str
    fingerprint: FileFingerprint


@dataclass(frozen=True, slots=True)
class QuarantineResult:
    original_path: str
    quarantine_path: str
    recovered: bool = False


class LocalQuarantine:
    """Preview and move local ``.strm`` files into a per-plan quarantine."""

    def __init__(self, *, allowed_roots: list[str | Path] | tuple[str | Path, ...], quarantine_root: str | Path) -> None:
        self._allowed_roots = tuple(Path(root) for root in allowed_roots)
        self._quarantine_root = Path(quarantine_root)

    async def preview(self, strm_path: str, plan_id: str) -> QuarantinePreview:
        source = self._resolve_allowed_file(strm_path)
        root_index, relative = self._relative_to_allowed_root(source)
        quarantine_root = self._resolve_quarantine_root(source)
        destination = quarantine_root / str(plan_id) / f"root-{root_index}" / relative
        return QuarantinePreview(
            original_path=str(source),
            quarantine_path=str(destination),
            fingerprint=self._fingerprint(source),
        )

    async def move(
        self,
        *,
        original_path: str,
        quarantine_path: str,
        fingerprint: FileFingerprint,
    ) -> QuarantineResult:
        source_candidate = self._resolve_allowed_path(original_path, strict=False)
        destination = self._resolve_quarantine_destination(quarantine_path)

        if destination.exists():
            if not destination.is_file():
                raise QuarantinePolicyError("QUARANTINE_CONFLICT")
            if not source_candidate.exists():
                if self._destination_matches_fingerprint(destination, fingerprint):
                    return QuarantineResult(original_path, quarantine_path, recovered=True)
                raise QuarantinePolicyError("QUARANTINE_CONFLICT")
            source = self._resolve_allowed_file(original_path)
            self._assert_source_fingerprint(source, fingerprint)
            if os.path.samefile(source, destination):
                self._fsync_file(destination)
                self._fsync_parent(destination)
                self._assert_source_fingerprint(source, fingerprint)
                source.unlink()
                self._fsync_parent(source)
                return QuarantineResult(original_path, quarantine_path, recovered=True)
            raise QuarantinePolicyError("QUARANTINE_CONFLICT")

        source = self._resolve_allowed_file(original_path)
        self._assert_source_fingerprint(source, fingerprint)
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(source, destination, follow_symlinks=False)
        except FileExistsError as exc:
            raise QuarantinePolicyError("QUARANTINE_CONFLICT") from exc
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
            return self._copy_across_devices(
                source=source,
                destination=destination,
                fingerprint=fingerprint,
                original_path=original_path,
                quarantine_path=quarantine_path,
            )

        try:
            self._fsync_file(destination)
            self._fsync_parent(destination)
            self._assert_source_fingerprint(source, fingerprint)
        except Exception:
            destination.unlink(missing_ok=True)
            with suppress(Exception):
                self._fsync_parent(destination)
            raise
        source.unlink()
        self._fsync_parent(source)
        return QuarantineResult(original_path, quarantine_path)

    def _copy_across_devices(
        self,
        *,
        source: Path,
        destination: Path,
        fingerprint: FileFingerprint,
        original_path: str,
        quarantine_path: str,
    ) -> QuarantineResult:
        temp_fd, temp_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
        temp_path = Path(temp_name)
        published = False
        try:
            source_digest = self._copy_source_to_fd(source, temp_fd, fingerprint)
            os.fsync(temp_fd)
            os.close(temp_fd)
            temp_fd = -1

            os.utime(temp_path, ns=(fingerprint.mtime_ns, fingerprint.mtime_ns), follow_symlinks=False)
            self._fsync_file(temp_path)
            self._assert_source_fingerprint(source, fingerprint)
            if self._sha256(source) != source_digest or self._sha256(temp_path) != source_digest:
                raise QuarantinePolicyError("QUARANTINE_COPY_VERIFY_FAILED")

            try:
                os.link(temp_path, destination, follow_symlinks=False)
            except FileExistsError as exc:
                raise QuarantinePolicyError("QUARANTINE_CONFLICT") from exc
            published = True
            temp_path.unlink()
            self._fsync_file(destination)
            self._fsync_parent(destination)

            self._assert_source_fingerprint(source, fingerprint)
            if self._sha256(source) != source_digest:
                raise QuarantinePolicyError("SOURCE_CHANGED_AFTER_PREVIEW")
            source.unlink()
            self._fsync_parent(source)
            return QuarantineResult(original_path, quarantine_path)
        except Exception:
            if published:
                destination.unlink(missing_ok=True)
                self._fsync_parent(destination)
            raise
        finally:
            if temp_fd >= 0:
                os.close(temp_fd)
            if temp_path.exists():
                temp_path.unlink()

    @staticmethod
    def _copy_source_to_fd(source: Path, destination_fd: int, fingerprint: FileFingerprint) -> str:
        digest = hashlib.sha256()
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        source_fd = os.open(source, flags)
        try:
            if not LocalQuarantine._stat_matches_fingerprint(os.fstat(source_fd), fingerprint):
                raise QuarantinePolicyError("SOURCE_CHANGED_AFTER_PREVIEW")
            with os.fdopen(os.dup(source_fd), "rb", closefd=True) as reader, os.fdopen(os.dup(destination_fd), "wb", closefd=True) as writer:
                while chunk := reader.read(1024 * 1024):
                    digest.update(chunk)
                    writer.write(chunk)
                writer.flush()
            if not LocalQuarantine._stat_matches_fingerprint(os.fstat(source_fd), fingerprint):
                raise QuarantinePolicyError("SOURCE_CHANGED_AFTER_PREVIEW")
        finally:
            os.close(source_fd)
        return digest.hexdigest()

    def _resolve_allowed_file(self, path: str) -> Path:
        resolved = self._resolve_allowed_path(path, strict=True)
        if not resolved.is_file():
            raise QuarantinePolicyError("LOCAL_SOURCE_NOT_FILE")
        return resolved

    def _resolve_allowed_path(self, path: str, *, strict: bool) -> Path:
        candidate = Path(str(path or ""))
        if not candidate.is_absolute():
            raise QuarantinePolicyError("LOCAL_PATH_NOT_ABSOLUTE")
        if candidate.suffix.lower() != ".strm":
            raise QuarantinePolicyError("LOCAL_PATH_NOT_STRM")
        try:
            resolved = candidate.resolve(strict=strict)
        except OSError as exc:
            raise QuarantinePolicyError("LOCAL_SOURCE_NOT_FOUND") from exc
        if strict:
            self._relative_to_allowed_root(resolved)
        else:
            parent = resolved.parent.resolve(strict=True)
            pseudo = parent / resolved.name
            self._relative_to_allowed_root(pseudo)
            resolved = pseudo
        return resolved

    def _relative_to_allowed_root(self, path: Path) -> tuple[int, Path]:
        last_error: Exception | None = None
        for index, root in enumerate(self._allowed_roots):
            try:
                root_resolved = root.resolve(strict=True)
                relative = path.relative_to(root_resolved)
            except (OSError, ValueError) as exc:
                last_error = exc
                continue
            return index, relative
        raise QuarantinePolicyError("LOCAL_PATH_OUTSIDE_ROOT") from last_error

    def _resolve_quarantine_root(self, _source: Path) -> Path:
        try:
            quarantine_root = self._quarantine_root.resolve(strict=True)
        except OSError as exc:
            raise QuarantinePolicyError("QUARANTINE_ROOT_NOT_FOUND") from exc
        for root in self._allowed_roots:
            try:
                quarantine_root.relative_to(root.resolve(strict=True))
            except (OSError, ValueError):
                continue
            raise QuarantinePolicyError("QUARANTINE_ROOT_INSIDE_MEDIA_ROOT")
        return quarantine_root

    def _resolve_quarantine_destination(self, path: str) -> Path:
        raw = Path(str(path or ""))
        if not raw.is_absolute():
            raise QuarantinePolicyError("QUARANTINE_PATH_NOT_ABSOLUTE")
        if raw.suffix.lower() != ".strm":
            raise QuarantinePolicyError("QUARANTINE_PATH_NOT_STRM")
        root = self._quarantine_root.resolve(strict=True)
        destination = raw.resolve(strict=False)
        try:
            destination.relative_to(root)
        except ValueError as exc:
            raise QuarantinePolicyError("QUARANTINE_PATH_OUTSIDE_ROOT") from exc
        return destination

    @staticmethod
    def _fingerprint(path: Path) -> FileFingerprint:
        stat = path.stat()
        return LocalQuarantine._fingerprint_from_stat(stat, sha256=LocalQuarantine._sha256(path))

    @staticmethod
    def _fingerprint_from_stat(stat: os.stat_result, *, sha256: str | None = None) -> FileFingerprint:
        return FileFingerprint(
            device=stat.st_dev,
            inode=stat.st_ino,
            size=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
            sha256=sha256,
        )

    @classmethod
    def _assert_source_fingerprint(cls, path: Path, expected: FileFingerprint) -> None:
        if not cls._has_strong_digest(expected):
            raise QuarantinePolicyError("SOURCE_CHANGED_AFTER_PREVIEW")
        try:
            current = cls._fingerprint(path)
        except OSError as exc:
            raise QuarantinePolicyError("SOURCE_CHANGED_AFTER_PREVIEW") from exc
        if not cls._fingerprint_matches_expected(current, expected):
            raise QuarantinePolicyError("SOURCE_CHANGED_AFTER_PREVIEW")

    @classmethod
    def _destination_matches_fingerprint(cls, path: Path, expected: FileFingerprint) -> bool:
        if not cls._has_strong_digest(expected):
            return False
        try:
            current = cls._fingerprint(path)
        except OSError:
            return False
        return current.size == expected.size and current.sha256 == expected.sha256

    @staticmethod
    def _has_strong_digest(fingerprint: FileFingerprint) -> bool:
        digest = fingerprint.sha256
        return digest is not None and len(digest) == 64 and all(char in "0123456789abcdef" for char in digest)

    @classmethod
    def _fingerprint_matches_expected(cls, current: FileFingerprint, expected: FileFingerprint) -> bool:
        return (
            current.device == expected.device
            and current.inode == expected.inode
            and current.size == expected.size
            and current.mtime_ns == expected.mtime_ns
            and current.sha256 == expected.sha256
            and cls._has_strong_digest(expected)
        )

    @staticmethod
    def _stat_matches_fingerprint(stat: os.stat_result, expected: FileFingerprint) -> bool:
        return stat.st_dev == expected.device and stat.st_ino == expected.inode and stat.st_size == expected.size and stat.st_mtime_ns == expected.mtime_ns

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        try:
            with os.fdopen(fd, "rb", closefd=False) as reader:
                while chunk := reader.read(1024 * 1024):
                    digest.update(chunk)
        finally:
            os.close(fd)
        return digest.hexdigest()

    @staticmethod
    def _fsync_file(path: Path) -> None:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    @staticmethod
    def _fsync_parent(path: Path) -> None:
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
