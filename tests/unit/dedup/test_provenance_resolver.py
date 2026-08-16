from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from services.dedup.models.media import MediaFile
from services.dedup.services.provenance_resolver import ProvenanceResolver


def write_strm(root: Path, name: str, target_url: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.write_text(f"{target_url}\n", encoding="utf-8")
    return path


def catalog_row(
    path: Path,
    *,
    playback_identity: str,
    cloud115_file_id: str | None,
    ownership_hint: str,
) -> SimpleNamespace:
    return SimpleNamespace(
        strm_path=str(path.resolve()),
        target_url=path.read_text(encoding="utf-8").strip(),
        playback_identity=playback_identity,
        cloud115_file_id=cloud115_file_id,
        cloud115_parent_cid=7,
        ownership_hint=ownership_hint,
        verified_account_identity="account-a" if ownership_hint == "owned" else None,
    )


class FakeCatalog:
    def __init__(self, rows: dict[str, SimpleNamespace]) -> None:
        self.rows = rows

    async def get_by_path(self, path: str) -> SimpleNamespace | None:
        return self.rows.get(str(Path(path).resolve()))


@pytest.mark.asyncio
async def test_strm_identity_resolves_to_owned_115_file(tmp_path: Path) -> None:
    media_root = tmp_path / "media"
    strm = write_strm(
        media_root,
        "Movie.strm",
        "https://media.example/play?fileId=42&shareCode=account-a",
    )
    row = catalog_row(
        strm,
        playback_identity="account-a:42",
        cloud115_file_id="42",
        ownership_hint="owned",
    )
    resolver = ProvenanceResolver(
        catalog=FakeCatalog({str(strm.resolve()): row}),
        account_identity="account-a",
    )
    result = await resolver.resolve(MediaFile(file_id="emby:9", path=str(strm), name="Movie.strm", size=10, data_source="emby"))

    assert result.ownership == "owned"
    assert result.cloud115_file_id == "42"
    assert result.cloud115_parent_cid == 7
    assert result.emby_item_id == "9"
    assert result.playback_identity == "account-a:42"


@pytest.mark.asyncio
async def test_shared_or_unverified_rows_never_expose_remote_file_id(tmp_path: Path) -> None:
    media_root = tmp_path / "media"
    shared_path = write_strm(
        media_root,
        "Shared.strm",
        "https://media.example/play?fileId=77&shareCode=foreign-share",
    )
    unverified_path = write_strm(
        media_root,
        "Unknown.strm",
        "https://media.example/play?fileId=88&shareCode=account-a",
    )
    rows = {
        str(shared_path.resolve()): catalog_row(
            shared_path,
            playback_identity="foreign-share:77",
            cloud115_file_id="77",
            ownership_hint="shared_reference",
        ),
        str(unverified_path.resolve()): catalog_row(
            unverified_path,
            playback_identity="account-a:88",
            cloud115_file_id="88",
            ownership_hint="",
        ),
    }
    resolver = ProvenanceResolver(catalog=FakeCatalog(rows), account_identity="account-a")

    shared = await resolver.resolve(MediaFile(file_id="emby:77", path=str(shared_path), name=shared_path.name, size=1, data_source="emby"))
    unresolved = await resolver.resolve(MediaFile(file_id="emby:88", path=str(unverified_path), name=unverified_path.name, size=1, data_source="emby"))

    assert shared.ownership == "shared_reference"
    assert unresolved.ownership == "unresolved"
    assert shared.cloud115_file_id is None
    assert unresolved.cloud115_file_id is None
    assert shared.cloud115_parent_cid is None
    assert unresolved.cloud115_parent_cid is None


@pytest.mark.asyncio
async def test_numeric_115_file_id_resolves_as_owned_without_catalog() -> None:
    resolver = ProvenanceResolver(catalog=FakeCatalog({}), account_identity="account-a")

    result = await resolver.resolve(MediaFile(file_id="42", path="/115/Movie.mkv", name="Movie.mkv", size=10, data_source="115", parent_id=7))

    assert result.data_source == "115"
    assert result.ownership == "owned"
    assert result.cloud115_file_id == "42"
    assert result.cloud115_parent_cid == 7
    assert result.strm_path is None


@pytest.mark.asyncio
async def test_emby_id_is_not_promoted_to_cloud115_file_id(tmp_path: Path) -> None:
    path = write_strm(tmp_path / "media", "Movie.strm", "https://media.example/play?fileId=42&shareCode=account-a")
    resolver = ProvenanceResolver(catalog=FakeCatalog({}), account_identity="account-a")

    result = await resolver.resolve(MediaFile(file_id="emby:42", path=str(path), name=path.name, size=10, data_source="emby"))

    assert result.emby_item_id == "42"
    assert result.ownership == "unresolved"
    assert result.cloud115_file_id is None
