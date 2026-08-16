"""Safe local STRM quarantine primitives for clean plans."""

from __future__ import annotations

import os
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
            if not destination.is_file() or self._fingerprint(destination) != fingerprint:
                raise QuarantinePolicyError("QUARANTINE_CONFLICT")
            if not source_candidate.exists():
                return QuarantineResult(original_path, quarantine_path, recovered=True)
            source = self._resolve_allowed_file(original_path)
            if os.path.samefile(source, destination) and self._fingerprint(source) == fingerprint:
                source.unlink()
                self._fsync_parent(source)
                return QuarantineResult(original_path, quarantine_path, recovered=True)
            raise QuarantinePolicyError("QUARANTINE_CONFLICT")

        source = self._resolve_allowed_file(original_path)
        if self._fingerprint(source) != fingerprint:
            raise QuarantinePolicyError("SOURCE_CHANGED_AFTER_PREVIEW")
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.link(source, destination, follow_symlinks=False)
        self._fsync_file(destination)
        self._fsync_parent(destination)
        source.unlink()
        self._fsync_parent(source)
        return QuarantineResult(original_path, quarantine_path)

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

    def _resolve_quarantine_root(self, source: Path) -> Path:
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
        if quarantine_root.stat().st_dev != source.stat().st_dev:
            raise QuarantinePolicyError("QUARANTINE_CROSS_DEVICE")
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
        return FileFingerprint(
            device=stat.st_dev,
            inode=stat.st_ino,
            size=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
        )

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
