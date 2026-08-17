from __future__ import annotations

import errno
import hashlib
import os
from pathlib import Path

import pytest

from services.dedup.models.clean_plan import FileFingerprint
from services.dedup.services.local_quarantine import LocalQuarantine, QuarantinePolicyError


@pytest.mark.asyncio
async def test_quarantine_preview_is_side_effect_free_and_move_links_then_unlinks(tmp_path: Path) -> None:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir()
    quarantine_root.mkdir()
    source = media_root / "Movie.strm"
    source.write_text("https://media.example/play?fileId=42\n", encoding="utf-8")

    quarantine = LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root)
    preview = await quarantine.preview(str(source), "plan-1")

    assert source.exists()
    assert not Path(preview.quarantine_path).exists()
    assert preview.quarantine_path.endswith("plan-1/root-0/Movie.strm")

    result = await quarantine.move(
        original_path=preview.original_path,
        quarantine_path=preview.quarantine_path,
        fingerprint=preview.fingerprint,
    )

    assert result.recovered is False
    assert not source.exists()
    assert Path(preview.quarantine_path).read_text(encoding="utf-8").startswith("https://media.example/play")


@pytest.mark.asyncio
async def test_quarantine_rejects_paths_outside_allowed_roots(tmp_path: Path) -> None:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    outside = tmp_path / "outside" / "Movie.strm"
    media_root.mkdir()
    quarantine_root.mkdir()
    outside.parent.mkdir()
    outside.write_text("x", encoding="utf-8")

    quarantine = LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root)

    with pytest.raises(QuarantinePolicyError) as exc_info:
        await quarantine.preview(str(outside), "plan-1")
    assert exc_info.value.code == "LOCAL_PATH_OUTSIDE_ROOT"


@pytest.mark.asyncio
async def test_quarantine_copies_across_devices_before_unlinking_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir()
    quarantine_root.mkdir()
    source = media_root / "Movie.strm"
    payload = "https://media.example/play?fileId=42\n"
    source.write_text(payload, encoding="utf-8")

    link_calls = 0
    original_link = os.link

    def raise_cross_device_once(*args: object, **kwargs: object) -> None:
        nonlocal link_calls
        link_calls += 1
        if link_calls == 1:
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        original_link(*args, **kwargs)

    monkeypatch.setattr(os, "link", raise_cross_device_once)
    quarantine = LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root)
    preview = await quarantine.preview(str(source), "plan-1")

    result = await quarantine.move(
        original_path=preview.original_path,
        quarantine_path=preview.quarantine_path,
        fingerprint=preview.fingerprint,
    )

    assert result.recovered is False
    assert not source.exists()
    assert Path(preview.quarantine_path).read_text(encoding="utf-8") == payload
    assert list(quarantine_root.rglob("*.tmp")) == []


@pytest.mark.asyncio
async def test_cross_device_copy_rejects_source_change_before_publish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir()
    quarantine_root.mkdir()
    source = media_root / "Movie.strm"
    source.write_text("original", encoding="utf-8")

    original_link = os.link
    link_calls = 0

    def raise_cross_device_once(*args: object, **kwargs: object) -> None:
        nonlocal link_calls
        link_calls += 1
        if link_calls == 1:
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        original_link(*args, **kwargs)

    original_copy = LocalQuarantine._copy_source_to_fd

    def mutate_after_copy(source_path: Path, destination_fd: int, fingerprint: object) -> str:
        digest = original_copy(source_path, destination_fd, fingerprint)  # type: ignore[arg-type]
        source_path.write_text("changed after copy", encoding="utf-8")
        return digest

    monkeypatch.setattr(os, "link", raise_cross_device_once)
    monkeypatch.setattr(LocalQuarantine, "_copy_source_to_fd", staticmethod(mutate_after_copy))
    quarantine = LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root)
    preview = await quarantine.preview(str(source), "plan-1")

    with pytest.raises(QuarantinePolicyError) as exc_info:
        await quarantine.move(
            original_path=preview.original_path,
            quarantine_path=preview.quarantine_path,
            fingerprint=preview.fingerprint,
        )

    assert exc_info.value.code == "SOURCE_CHANGED_AFTER_PREVIEW"
    assert source.read_text(encoding="utf-8") == "changed after copy"
    assert not Path(preview.quarantine_path).exists()
    assert list(quarantine_root.rglob("*.tmp")) == []


@pytest.mark.asyncio
async def test_cross_device_copy_failure_keeps_source_and_removes_partial_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir()
    quarantine_root.mkdir()
    source = media_root / "Movie.strm"
    source.write_text("original", encoding="utf-8")

    def raise_cross_device(*_args: object, **_kwargs: object) -> None:
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    def fail_during_copy(_source: Path, destination_fd: int, _fingerprint: object) -> str:
        os.write(destination_fd, b"partial")
        raise OSError("copy failed")

    monkeypatch.setattr(os, "link", raise_cross_device)
    monkeypatch.setattr(LocalQuarantine, "_copy_source_to_fd", staticmethod(fail_during_copy))
    quarantine = LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root)
    preview = await quarantine.preview(str(source), "plan-1")

    with pytest.raises(OSError, match="copy failed"):
        await quarantine.move(
            original_path=preview.original_path,
            quarantine_path=preview.quarantine_path,
            fingerprint=preview.fingerprint,
        )

    assert source.read_text(encoding="utf-8") == "original"
    assert not Path(preview.quarantine_path).exists()
    assert list(quarantine_root.rglob("*.tmp")) == []


@pytest.mark.asyncio
async def test_existing_cross_device_destination_is_always_a_conflict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir()
    quarantine_root.mkdir()
    source = media_root / "Movie.strm"
    source.write_text("same payload", encoding="utf-8")

    original_link = os.link
    link_calls = 0

    def raise_cross_device_once(*args: object, **kwargs: object) -> None:
        nonlocal link_calls
        link_calls += 1
        if link_calls == 1:
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        original_link(*args, **kwargs)

    monkeypatch.setattr(os, "link", raise_cross_device_once)
    quarantine = LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root)
    preview = await quarantine.preview(str(source), "plan-1")
    destination = Path(preview.quarantine_path)
    destination.parent.mkdir(parents=True)
    destination.write_text("same payload", encoding="utf-8")
    os.utime(destination, ns=(preview.fingerprint.mtime_ns, preview.fingerprint.mtime_ns))

    with pytest.raises(QuarantinePolicyError) as exc_info:
        await quarantine.move(
            original_path=preview.original_path,
            quarantine_path=preview.quarantine_path,
            fingerprint=preview.fingerprint,
        )

    assert exc_info.value.code == "QUARANTINE_CONFLICT"
    assert source.exists()
    assert destination.read_text(encoding="utf-8") == "same payload"


def test_file_fingerprint_serializes_sha256_and_keeps_legacy_digest_missing() -> None:
    fingerprint = FileFingerprint.from_dict(
        {
            "device": 1,
            "inode": 2,
            "size": 3,
            "mtime_ns": 4,
            "sha256": "f" * 64,
        }
    )
    assert fingerprint is not None
    assert getattr(fingerprint, "sha256", None) == "f" * 64
    assert fingerprint.to_dict()["sha256"] == "f" * 64

    legacy = FileFingerprint.from_dict(
        {
            "device": 1,
            "inode": 2,
            "size": 3,
            "mtime_ns": 4,
        }
    )

    assert legacy is not None
    assert getattr(legacy, "sha256", "unexpected") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("failing_call", ["fsync_file", "fsync_parent"])
async def test_hardlink_durability_failure_keeps_source_and_removes_destination(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failing_call: str,
) -> None:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir()
    quarantine_root.mkdir()
    source = media_root / "Movie.strm"
    payload = "https://media.example/play?fileId=42\n"
    source.write_text(payload, encoding="utf-8")

    quarantine = LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root)
    preview = await quarantine.preview(str(source), "plan-1")
    destination = Path(preview.quarantine_path)
    fail_once = True
    original_fsync_file = LocalQuarantine._fsync_file
    original_fsync_parent = LocalQuarantine._fsync_parent

    def flaky_fsync_file(path: Path) -> None:
        nonlocal fail_once
        if failing_call == "fsync_file" and path == destination and fail_once:
            fail_once = False
            raise OSError("fsync file failed")
        original_fsync_file(path)

    def flaky_fsync_parent(path: Path) -> None:
        nonlocal fail_once
        if failing_call == "fsync_parent" and path == destination and fail_once:
            fail_once = False
            raise OSError("fsync parent failed")
        original_fsync_parent(path)

    monkeypatch.setattr(LocalQuarantine, "_fsync_file", staticmethod(flaky_fsync_file))
    monkeypatch.setattr(LocalQuarantine, "_fsync_parent", staticmethod(flaky_fsync_parent))

    with pytest.raises(OSError, match=failing_call.replace("_", " ")):
        await quarantine.move(
            original_path=preview.original_path,
            quarantine_path=preview.quarantine_path,
            fingerprint=preview.fingerprint,
        )

    assert source.read_text(encoding="utf-8") == payload
    assert not destination.exists()


@pytest.mark.asyncio
async def test_missing_source_destination_same_size_mtime_but_different_digest_is_conflict(tmp_path: Path) -> None:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir()
    quarantine_root.mkdir()
    source = media_root / "Movie.strm"
    source.write_bytes(b"AAAA")

    quarantine = LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root)
    preview = await quarantine.preview(str(source), "plan-1")
    destination = Path(preview.quarantine_path)
    source.unlink()
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"BBBB")
    os.utime(destination, ns=(preview.fingerprint.mtime_ns, preview.fingerprint.mtime_ns))

    with pytest.raises(QuarantinePolicyError) as exc_info:
        await quarantine.move(
            original_path=preview.original_path,
            quarantine_path=preview.quarantine_path,
            fingerprint=preview.fingerprint,
        )

    assert exc_info.value.code == "QUARANTINE_CONFLICT"
    assert not source.exists()
    assert destination.read_bytes() == b"BBBB"


@pytest.mark.asyncio
async def test_missing_source_destination_matching_preview_digest_recovers_even_when_metadata_differs(tmp_path: Path) -> None:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir()
    quarantine_root.mkdir()
    source = media_root / "Movie.strm"
    payload = b"frozen payload"
    source.write_bytes(payload)

    quarantine = LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root)
    preview = await quarantine.preview(str(source), "plan-1")
    assert preview.fingerprint.sha256 == hashlib.sha256(payload).hexdigest()
    destination = Path(preview.quarantine_path)
    source.unlink()
    destination.parent.mkdir(parents=True)
    destination.write_bytes(payload)
    shifted_mtime = preview.fingerprint.mtime_ns + 1_000_000_000
    os.utime(destination, ns=(shifted_mtime, shifted_mtime))

    result = await quarantine.move(
        original_path=preview.original_path,
        quarantine_path=preview.quarantine_path,
        fingerprint=preview.fingerprint,
    )

    assert result.recovered is True
    assert destination.read_bytes() == payload


@pytest.mark.asyncio
async def test_missing_source_legacy_fingerprint_without_digest_does_not_recover(tmp_path: Path) -> None:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir()
    quarantine_root.mkdir()
    source = media_root / "Movie.strm"
    payload = b"legacy payload"
    source.write_bytes(payload)

    quarantine = LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root)
    preview = await quarantine.preview(str(source), "plan-1")
    legacy_fingerprint = FileFingerprint.from_dict(
        {
            "device": preview.fingerprint.device,
            "inode": preview.fingerprint.inode,
            "size": preview.fingerprint.size,
            "mtime_ns": preview.fingerprint.mtime_ns,
        }
    )
    assert legacy_fingerprint is not None
    destination = Path(preview.quarantine_path)
    source.unlink()
    destination.parent.mkdir(parents=True)
    destination.write_bytes(payload)
    os.utime(destination, ns=(preview.fingerprint.mtime_ns, preview.fingerprint.mtime_ns))

    with pytest.raises(QuarantinePolicyError) as exc_info:
        await quarantine.move(
            original_path=preview.original_path,
            quarantine_path=preview.quarantine_path,
            fingerprint=legacy_fingerprint,
        )

    assert exc_info.value.code == "QUARANTINE_CONFLICT"
    assert destination.read_bytes() == payload


@pytest.mark.asyncio
async def test_samefile_recovery_fsyncs_and_rechecks_fingerprint_before_unlinking_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir()
    quarantine_root.mkdir()
    source = media_root / "Movie.strm"
    source.write_text("samefile payload", encoding="utf-8")

    quarantine = LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root)
    preview = await quarantine.preview(str(source), "plan-1")
    destination = Path(preview.quarantine_path)
    destination.parent.mkdir(parents=True)
    os.link(source, destination, follow_symlinks=False)

    events: list[tuple[str, Path]] = []
    original_fsync_file = LocalQuarantine._fsync_file
    original_fsync_parent = LocalQuarantine._fsync_parent
    original_assert = LocalQuarantine._assert_source_fingerprint
    original_unlink = Path.unlink

    def instrumented_fsync_file(path: Path) -> None:
        events.append(("fsync_file", path))
        original_fsync_file(path)

    def instrumented_fsync_parent(path: Path) -> None:
        events.append(("fsync_parent", path))
        original_fsync_parent(path)

    def instrumented_assert(cls: type[LocalQuarantine], path: Path, expected: FileFingerprint) -> None:
        events.append(("assert_source", path))
        original_assert(path, expected)

    def instrumented_unlink(self: Path, missing_ok: bool = False) -> None:
        if self == source:
            events.append(("unlink_source", self))
        original_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(LocalQuarantine, "_fsync_file", staticmethod(instrumented_fsync_file))
    monkeypatch.setattr(LocalQuarantine, "_fsync_parent", staticmethod(instrumented_fsync_parent))
    monkeypatch.setattr(LocalQuarantine, "_assert_source_fingerprint", classmethod(instrumented_assert))
    monkeypatch.setattr(Path, "unlink", instrumented_unlink)

    result = await quarantine.move(
        original_path=preview.original_path,
        quarantine_path=preview.quarantine_path,
        fingerprint=preview.fingerprint,
    )

    assert result.recovered is True
    assert not source.exists()
    assert destination.read_text(encoding="utf-8") == "samefile payload"
    fsync_file_index = events.index(("fsync_file", destination))
    fsync_parent_index = events.index(("fsync_parent", destination))
    unlink_index = events.index(("unlink_source", source))
    assert fsync_file_index < fsync_parent_index < unlink_index
    assert any(name == "assert_source" and path == source and fsync_parent_index < index < unlink_index for index, (name, path) in enumerate(events))
