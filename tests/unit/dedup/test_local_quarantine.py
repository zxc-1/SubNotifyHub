from __future__ import annotations

from pathlib import Path

import pytest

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
