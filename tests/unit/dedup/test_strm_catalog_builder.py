from __future__ import annotations

import threading
from pathlib import Path

import pytest


@pytest.mark.asyncio
async def test_native_catalog_uses_exact_managed_path_without_storing_grants(tmp_path):
    from domain.media_workflows.library import CloudEntry
    from services.dedup.services.strm_catalog_builder import StrmCatalogBuilder

    managed = tmp_path / "Film.strm"
    copy = tmp_path / "Copy.strm"
    target = "https://player.invalid/prefix/media/play/artifact_A?grant=private-grant&token=private-token&fileId=13"
    for path in (managed, copy):
        path.write_text(target)

    class NativeCatalog:
        async def resolve_artifact(self, artifact_id, *, absolute_path=None):
            assert artifact_id == "artifact_A"
            if absolute_path == str(managed.resolve()):
                return CloudEntry("bound", "42", "7", "Film.mkv", False, 4, None, None, None)
            return None

    def legacy_lookup(target):
        pytest.fail("Native playback must resolve through the artifact catalog")

    rows = await StrmCatalogBuilder(
        catalog=FakeCatalog(), roots=[tmp_path], account_identity="current", artifact_catalog=lambda: NativeCatalog(), ownership_facts=legacy_lookup
    ).rebuild()
    assert len(rows) == 2 and "private-" not in repr(rows)
    copied, real = rows
    assert (copied.ownership_hint, copied.cloud115_file_id) == ("unresolved", None)
    assert (real.ownership_hint, real.verified_account_identity, real.cloud115_file_id, real.cloud115_parent_cid) == ("owned", "current", "42", 7)
    assert real.target_url == "/media/play/artifact_A" and real.playback_identity == "native:artifact_A"


class FakeCatalog:
    def __init__(self) -> None:
        self.rows = []

    async def replace_snapshot(self, rows, *, connection=None):  # noqa: ANN001
        assert connection is None
        self.rows = list(rows)


@pytest.mark.asyncio
async def test_builder_collects_filesystem_facts_off_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.dedup.services import strm_catalog_builder as module

    loop_thread = threading.get_ident()
    observed: dict[str, int] = {}

    def fake_iter_catalog_paths(_roots: tuple[Path, ...]) -> list[Path]:
        observed["filesystem_thread"] = threading.get_ident()
        return []

    monkeypatch.setattr(module, "_iter_catalog_paths", fake_iter_catalog_paths)
    catalog = FakeCatalog()
    builder = module.StrmCatalogBuilder(catalog=catalog, roots=[])

    rows = await builder.rebuild()

    assert rows == []
    assert observed["filesystem_thread"] != loop_thread


@pytest.mark.asyncio
async def test_builder_materializes_strm_facts_once_and_defaults_external_share_to_shared_reference(tmp_path: Path) -> None:
    from services.dedup.services.strm_catalog_builder import StrmCatalogBuilder

    media_root = tmp_path / "media"
    media_root.mkdir()
    poster = media_root / "Movie-poster.jpg"
    poster.write_bytes(b"poster")
    strm = media_root / "Movie.strm"
    strm.write_text(
        "https://media.example/play?fileId=42&shareCode=foreign-share&fileName=Movie.mkv&parentCid=7\n",
        encoding="utf-8",
    )
    catalog = FakeCatalog()

    builder = StrmCatalogBuilder(
        catalog=catalog,
        roots=[media_root],
        account_identity="account-a",
        clock=lambda: "2026-08-17T00:00:00+00:00",
    )
    rows = await builder.rebuild()

    assert len(rows) == 1
    row = rows[0]
    assert row.strm_path == str(strm.resolve())
    assert row.target_url.startswith("https://media.example/play")
    assert row.playback_identity == "foreign-share:42"
    assert row.cloud115_file_id == "42"
    assert row.cloud115_parent_cid == 7
    assert row.ownership_hint == "shared_reference"
    assert row.verified_account_identity is None
    assert row.media_key == "movie"
    assert row.loose_key == "movie"
    assert row.poster_path == str(poster)
    assert row.mtime_ns == strm.stat().st_mtime_ns
    assert row.size_bytes == strm.stat().st_size
    assert row.indexed_at == "2026-08-17T00:00:00+00:00"
    assert catalog.rows == rows


@pytest.mark.asyncio
async def test_builder_accepts_only_explicitly_verified_ownership_facts(tmp_path: Path) -> None:
    from services.dedup.services.strm_catalog_builder import StrmCatalogBuilder

    media_root = tmp_path / "media"
    media_root.mkdir()
    strm = media_root / "Movie.strm"
    strm.write_text("https://media.example/play?fileId=42&shareCode=account-a\n", encoding="utf-8")
    catalog = FakeCatalog()

    builder = StrmCatalogBuilder(
        catalog=catalog,
        roots=[media_root],
        account_identity="account-a",
        ownership_facts=lambda _target: {
            "verified_account_identity": "account-a",
        },
    )
    rows = await builder.rebuild()

    assert rows[0].ownership_hint == "owned"
    assert rows[0].verified_account_identity == "account-a"


@pytest.mark.asyncio
async def test_builder_accepts_authenticated_alphanumeric_pick_code(tmp_path: Path) -> None:
    from services.dedup.services.strm_catalog_builder import StrmCatalogBuilder

    media_root = tmp_path / "media"
    media_root.mkdir()
    strm = media_root / "Movie.strm"
    strm.write_text("https://media.example/play?fileId=pickcode42\n", encoding="utf-8")
    catalog = FakeCatalog()

    builder = StrmCatalogBuilder(
        catalog=catalog,
        roots=[media_root],
        account_identity="account-a",
        ownership_facts=lambda _target: {
            "ownership_hint": "owned",
            "verified_account_identity": "account-a",
            "cloud115_file_id": "42001",
            "cloud115_parent_cid": 7,
        },
    )

    rows = await builder.rebuild()

    assert rows[0].cloud115_reference == "pickcode42"
    assert rows[0].cloud115_file_id == "42001"
    assert rows[0].cloud115_parent_cid == 7
    assert rows[0].ownership_hint == "owned"
    assert rows[0].verified_account_identity == "account-a"


@pytest.mark.asyncio
async def test_builder_accepts_authenticated_plain_cloud_path_mapping(tmp_path: Path) -> None:
    from services.dedup.services.strm_catalog_builder import StrmCatalogBuilder

    media_root = tmp_path / "media"
    media_root.mkdir()
    strm = media_root / "Movie.strm"
    strm.write_text("emby/Movies/Movie%20One.mkv\n", encoding="utf-8")

    builder = StrmCatalogBuilder(
        catalog=FakeCatalog(),
        roots=[media_root],
        account_identity="account-a",
        ownership_facts=lambda target: {
            "ownership_hint": "owned",
            "verified_account_identity": "account-a",
            "cloud115_file_id": "42001",
            "cloud115_parent_cid": 7,
        }
        if target == "emby/Movies/Movie%20One.mkv"
        else None,
    )

    rows = await builder.rebuild()

    assert rows[0].cloud115_reference is None
    assert rows[0].cloud115_file_id == "42001"
    assert rows[0].cloud115_parent_cid == 7
    assert rows[0].ownership_hint == "owned"
    assert rows[0].verified_account_identity == "account-a"


@pytest.mark.asyncio
async def test_builder_matches_strm_relative_path_when_target_is_a_url(tmp_path: Path) -> None:
    from services.dedup.services.strm_catalog_builder import StrmCatalogBuilder

    media_root = tmp_path / "media"
    strm = media_root / "emby" / "Movies" / "Movie One.mkv.strm"
    strm.parent.mkdir(parents=True)
    strm.write_text("https://media.example/play?shareCode=foreign\n", encoding="utf-8")

    builder = StrmCatalogBuilder(
        catalog=FakeCatalog(),
        roots=[media_root],
        account_identity="account-a",
        ownership_facts=lambda target: {
            "ownership_hint": "owned",
            "verified_account_identity": "account-a",
            "cloud115_file_id": "42001",
            "cloud115_parent_cid": 7,
        }
        if target == "emby/Movies/Movie One.mkv"
        else None,
    )

    rows = await builder.rebuild()

    assert rows[0].cloud115_file_id == "42001"
    assert rows[0].cloud115_parent_cid == 7
    assert rows[0].ownership_hint == "owned"


@pytest.mark.asyncio
async def test_builder_never_promotes_pick_code_without_numeric_fid_mapping(tmp_path: Path) -> None:
    from services.dedup.services.strm_catalog_builder import StrmCatalogBuilder

    media_root = tmp_path / "media"
    media_root.mkdir()
    strm = media_root / "Movie.strm"
    strm.write_text("https://media.example/play?fileId=pickcode42\n", encoding="utf-8")

    builder = StrmCatalogBuilder(
        catalog=FakeCatalog(),
        roots=[media_root],
        account_identity="account-a",
        ownership_facts=lambda _target: {
            "ownership_hint": "owned",
            "verified_account_identity": "account-a",
        },
    )

    rows = await builder.rebuild()

    assert rows[0].cloud115_reference == "pickcode42"
    assert rows[0].cloud115_file_id is None
    assert rows[0].ownership_hint == "unresolved"


@pytest.mark.asyncio
@pytest.mark.parametrize("account_identity", ["", "account-b"])
async def test_builder_rejects_missing_or_mismatched_runtime_identity(
    tmp_path: Path,
    account_identity: str,
) -> None:
    from services.dedup.services.strm_catalog_builder import StrmCatalogBuilder

    media_root = tmp_path / "media"
    media_root.mkdir()
    strm = media_root / "Movie.strm"
    strm.write_text("https://media.example/play?fileId=42\n", encoding="utf-8")
    catalog = FakeCatalog()

    builder = StrmCatalogBuilder(
        catalog=catalog,
        roots=[media_root],
        account_identity=account_identity,
        ownership_facts=lambda _target: {
            "ownership_hint": "owned",
            "verified_account_identity": "account-a",
        },
    )
    rows = await builder.rebuild()

    assert rows[0].ownership_hint == "unresolved"
    assert rows[0].verified_account_identity is None


@pytest.mark.asyncio
async def test_builder_does_not_treat_matching_share_code_as_account_identity(tmp_path: Path) -> None:
    from services.dedup.services.strm_catalog_builder import StrmCatalogBuilder

    media_root = tmp_path / "media"
    media_root.mkdir()
    strm = media_root / "Movie.strm"
    strm.write_text("https://media.example/play?fileId=42&shareCode=account-a\n", encoding="utf-8")
    catalog = FakeCatalog()

    builder = StrmCatalogBuilder(catalog=catalog, roots=[media_root], account_identity="account-a")
    rows = await builder.rebuild()

    assert rows[0].playback_identity == "account-a:42"
    assert rows[0].ownership_hint == "unresolved"
    assert rows[0].verified_account_identity is None


@pytest.mark.asyncio
async def test_builder_requires_numeric_file_id_before_accepting_owned_fact(tmp_path: Path) -> None:
    from services.dedup.services.strm_catalog_builder import StrmCatalogBuilder

    media_root = tmp_path / "media"
    media_root.mkdir()
    strm = media_root / "MissingId.strm"
    strm.write_text("https://media.example/play?shareCode=account-a\n", encoding="utf-8")
    catalog = FakeCatalog()

    builder = StrmCatalogBuilder(
        catalog=catalog,
        roots=[media_root],
        account_identity="account-a",
        ownership_facts=lambda _target: {
            "ownership_hint": "owned",
            "verified_account_identity": "account-a",
        },
    )
    rows = await builder.rebuild()

    assert rows[0].ownership_hint == "unresolved"
    assert rows[0].verified_account_identity is None
