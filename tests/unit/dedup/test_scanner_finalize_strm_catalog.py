from __future__ import annotations

import asyncio
from inspect import isawaitable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import services.dedup as dedup_module
from services.dedup.models.media import DuplicateGroup, MediaFile
from services.dedup.models.provenance import MediaProvenance
from services.dedup.services import scanner_finalize
from services.dedup.stores.task_store import TaskStore


@pytest.mark.asyncio
async def test_enrich_group_provenance_does_not_hide_invalid_file_objects() -> None:
    class _ReadOnlyFile:
        @property
        def provenance(self) -> None:
            return None

        @provenance.setter
        def provenance(self, value: object) -> None:  # noqa: ARG002
            raise RuntimeError("provenance is read-only")

    class _Resolver:
        async def resolve(self, file: object, *, task_id: str) -> MediaProvenance:  # noqa: ARG002
            return MediaProvenance(
                data_source="unknown",
                strm_path=None,
                playback_identity=None,
                cloud115_file_id=None,
                cloud115_parent_cid=None,
                emby_item_id=None,
                ownership="unresolved",
            )

    scanner = SimpleNamespace(_provenance_resolver=_Resolver())
    groups = [SimpleNamespace(files=[_ReadOnlyFile()])]

    with pytest.raises(RuntimeError, match="provenance is read-only"):
        await scanner_finalize._enrich_group_provenance(scanner, "task-1", groups)


@pytest.mark.asyncio
async def test_persist_scan_history_rebuilds_catalog_before_enriching_and_persisting(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []
    media_file = MediaFile(file_id="emby:9", path="/library/Movie.strm", name="Movie.strm", size=1, data_source="emby")
    groups = [
        DuplicateGroup(
            group_id="group-1",
            media_title="Movie",
            media_id="tmdb:1",
            media_type="movie",
            file_count=1,
            total_size=1,
            reclaimable_size=1,
            files=[media_file],
        )
    ]

    class _Builder:
        async def rebuild(self) -> None:
            calls.append("catalog")

    class _Resolver:
        async def resolve(self, file: MediaFile, *, task_id: str | None = None) -> MediaProvenance:
            calls.append(("resolve", file.file_id, task_id))
            return MediaProvenance(
                data_source="emby",
                strm_path="/library/Movie.strm",
                playback_identity="account-a:42",
                cloud115_file_id="42",
                cloud115_parent_cid=7,
                emby_item_id="9",
                ownership="owned",
            )

    class _ScanStore:
        async def save(self, result: Any) -> Any:
            calls.append(("history", getattr(result.groups[0].files[0].provenance, "ownership", None)))
            return result

    class _IndexService:
        async def replace_task_snapshot(self, task_id: str, snapshot: Any) -> None:
            calls.append(("index", task_id, getattr(snapshot[0].files[0].provenance, "ownership", None)))

    class _TaskStore:
        async def get_task(self, task_id: str) -> Any:
            return SimpleNamespace(task_id=task_id, completed_at="2026-08-17T00:00:00+00:00")

    scanner = SimpleNamespace(
        _task_store=_TaskStore(),
        _strm_catalog_builder=_Builder(),
        _provenance_resolver=_Resolver(),
    )
    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: _ScanStore())
    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    await scanner_finalize._persist_scan_history(
        scanner,
        "task-1",
        SimpleNamespace(target="all"),
        groups,
        total_groups=1,
        total_files=1,
        total_reclaimable=0,
        total_scanned=1,
    )

    assert calls == [
        "catalog",
        ("resolve", "emby:9", "task-1"),
        ("history", "owned"),
        ("index", "task-1", "owned"),
    ]


@pytest.mark.asyncio
async def test_persist_scan_history_derives_owned_115_ids_without_trusting_share_code(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []
    owned_115_file = MediaFile(file_id="42", path="/cloud115/owned.mkv", name="owned.mkv", size=1, data_source="115")
    strm_file = MediaFile(file_id="emby:9", path="/library/Movie.strm", name="Movie.strm", size=1, data_source="emby")
    groups = [
        DuplicateGroup(
            group_id="group-115",
            media_title="Owned 115",
            media_id="115:42",
            media_type="movie",
            file_count=1,
            total_size=1,
            reclaimable_size=1,
            files=[owned_115_file],
        ),
        DuplicateGroup(
            group_id="group-strm",
            media_title="STRM Movie",
            media_id="tmdb:1",
            media_type="movie",
            file_count=1,
            total_size=1,
            reclaimable_size=1,
            files=[strm_file],
        ),
    ]

    class _Builder:
        def __init__(self) -> None:
            self._ownership_facts = None

        async def rebuild(self) -> None:
            owned_result = self._ownership_facts("https://media.example/play?fileId=42&shareCode=foreign-share")
            if isawaitable(owned_result):
                owned_result = await owned_result
            foreign_result = self._ownership_facts("https://media.example/play?fileId=77&shareCode=foreign-share")
            if isawaitable(foreign_result):
                foreign_result = await foreign_result
            calls.append(("owned", owned_result))
            calls.append(("foreign", foreign_result))

    class _Resolver:
        _account_identity = "account-a"

        async def resolve(self, file: MediaFile, *, task_id: str | None = None) -> MediaProvenance:
            del task_id
            if file.data_source == "115":
                return MediaProvenance(
                    data_source="115",
                    strm_path=None,
                    playback_identity=None,
                    cloud115_file_id=file.file_id,
                    cloud115_parent_cid=file.parent_id,
                    emby_item_id=None,
                    ownership="owned",
                )
            return MediaProvenance(
                data_source="emby",
                strm_path=file.path,
                playback_identity="foreign-share:77",
                cloud115_file_id=None,
                cloud115_parent_cid=None,
                emby_item_id="9",
                ownership="shared_reference",
            )

    class _ScanStore:
        async def save(self, result: Any) -> Any:
            calls.append(("history", result.groups[1].files[0].provenance.ownership))
            return result

    class _IndexService:
        async def replace_task_snapshot(self, task_id: str, snapshot: Any) -> None:
            calls.append(("index", task_id, snapshot[1].files[0].provenance.ownership))

    class _TaskStore:
        async def get_task(self, task_id: str) -> Any:
            return SimpleNamespace(task_id=task_id, completed_at="2026-08-17T00:00:00+00:00")

    scanner = SimpleNamespace(
        _task_store=_TaskStore(),
        _strm_catalog_builder=_Builder(),
        _provenance_resolver=_Resolver(),
    )
    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: _ScanStore())
    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    await scanner_finalize._persist_scan_history(
        scanner,
        "task-115",
        SimpleNamespace(target="all"),
        groups,
        total_groups=2,
        total_files=2,
        total_reclaimable=0,
        total_scanned=2,
    )

    owned_result = calls[0][1]
    foreign_result = calls[1][1]

    assert owned_result["verified_account_identity"] == "account-a"
    assert owned_result["ownership_hint"] == "owned"
    assert foreign_result is None
    assert calls[2] == ("history", "shared_reference")
    assert calls[3] == ("index", "task-115", "shared_reference")


def test_scanner_ownership_facts_require_file_id_seen_in_authenticated_115_scan() -> None:
    from services.dedup.services.scanner import MediaScanner

    scanner = MediaScanner(
        task_store=object(),
        quality_scorer=object(),
        incremental_store=object(),
        strm_catalog_builder=object(),
        provenance_resolver=object(),
    )
    scanner._account_identity = "account-a"
    scanner._owned_cloud115_file_ids = {"42"}

    owned = scanner._ownership_facts_for_target("https://media.example/play?fileId=42&shareCode=foreign")
    shared = scanner._ownership_facts_for_target("https://media.example/play?fileId=77&shareCode=foreign")

    assert owned == {
        "ownership_hint": "owned",
        "verified_account_identity": scanner._account_identity,
        "cloud115_file_id": "42",
        "cloud115_parent_cid": None,
    }
    assert shared is None


def test_scanner_ownership_facts_accept_pick_code_seen_in_authenticated_115_scan() -> None:
    from services.dedup.services.scanner import MediaScanner

    scanner = MediaScanner(
        task_store=object(),
        quality_scorer=object(),
        incremental_store=object(),
        strm_catalog_builder=object(),
        provenance_resolver=object(),
    )
    scanner._account_identity = "account-a"
    scanner._owned_cloud115_files_by_reference = {
        "pickcode42": {"cloud115_file_id": "42001", "cloud115_parent_cid": 7},
    }

    owned = scanner._ownership_facts_for_target("https://media.example/play?fileId=pickcode42")

    assert owned == {
        "ownership_hint": "owned",
        "verified_account_identity": scanner._account_identity,
        "cloud115_file_id": "42001",
        "cloud115_parent_cid": 7,
    }


def test_authenticated_115_snapshot_collects_numeric_ids_and_pick_codes() -> None:
    files = [
        MediaFile(
            file_id="42001",
            path="/Movie.mkv",
            name="Movie.mkv",
            size=10,
            pick_code="pickcode42",
            data_source="115",
            parent_id=7,
        )
    ]

    references = scanner_finalize._owned_115_file_ids_from_files(files)

    assert references == {"42001", "pickcode42"}

    mapped = scanner_finalize._owned_115_files_by_reference_from_files(files)
    assert mapped == {
        "42001": {"cloud115_file_id": "42001", "cloud115_parent_cid": 7},
        "pickcode42": {"cloud115_file_id": "42001", "cloud115_parent_cid": 7},
    }


def test_catalog_ownership_uses_complete_scan_snapshot_not_only_duplicate_groups() -> None:
    scanner = SimpleNamespace(
        _owned_cloud115_file_ids={"42"},
        _provenance_resolver=SimpleNamespace(_account_identity="account-a"),
    )

    facts = scanner_finalize._ownership_facts_from_scan(scanner, [])

    assert facts is not None
    result = facts("https://media.example/play?fileId=42&shareCode=foreign")
    if isawaitable(result):
        result = asyncio.run(result)
    assert result == {
        "ownership_hint": "owned",
        "verified_account_identity": "account-a",
        "cloud115_file_id": "42",
        "cloud115_parent_cid": None,
    }


@pytest.mark.parametrize(
    "target_path",
    [
        "emby/Movies/Movie%20One.mkv",
        "/emby//Movies/Movie One.mkv",
        r"emby\Movies\Movie One.mkv",
    ],
)
def test_catalog_ownership_matches_plain_strm_target_to_authenticated_115_path(target_path: str) -> None:
    owned_file = MediaFile(
        file_id="42001",
        path="/emby/Movies/Movie One.mkv",
        name="Movie One.mkv",
        size=10,
        data_source="115",
        parent_id=7,
    )
    scanner = SimpleNamespace(_provenance_resolver=SimpleNamespace(_account_identity="account-a"))

    facts = scanner_finalize._ownership_facts_from_scan(
        scanner,
        [SimpleNamespace(files=[owned_file])],
    )

    assert facts is not None
    result = facts(target_path)
    if isawaitable(result):
        result = asyncio.run(result)
    assert result == {
        "ownership_hint": "owned",
        "verified_account_identity": "account-a",
        "cloud115_file_id": "42001",
        "cloud115_parent_cid": 7,
    }


def test_catalog_ownership_does_not_authorize_ambiguous_authenticated_115_path() -> None:
    files = [
        MediaFile(file_id="42001", path="/emby/Movie.mkv", name="Movie.mkv", size=10, data_source="115"),
        MediaFile(file_id="42002", path="emby//Movie.mkv", name="Movie.mkv", size=10, data_source="115"),
    ]
    scanner = SimpleNamespace(_provenance_resolver=SimpleNamespace(_account_identity="account-a"))

    facts = scanner_finalize._ownership_facts_from_scan(
        scanner,
        [SimpleNamespace(files=files)],
    )

    assert facts is not None
    result = facts("emby/Movie.mkv")
    if isawaitable(result):
        result = asyncio.run(result)
    assert result is None


@pytest.mark.asyncio
async def test_persist_scan_history_materializes_merged_group_poster_and_strm_paths(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    media_root = tmp_path / "Movie [tmdbid=667717]"
    media_root.mkdir()
    poster_path = media_root / "poster.jpg"
    poster_path.write_bytes(b"poster")
    first_strm = media_root / "Movie.1080p.mkv.strm"
    second_strm = media_root / "Movie.2160p.mkv.strm"
    first_url = "https://media.example/play?fileId=41"
    second_url = "https://media.example/play?fileId=42"
    first_strm.write_text(first_url, encoding="utf-8")
    second_strm.write_text(second_url, encoding="utf-8")

    groups = [
        DuplicateGroup(
            group_id="raw-a",
            media_title="Movie 1080p",
            media_id="",
            media_type="movie",
            file_count=2,
            total_size=200,
            reclaimable_size=100,
            files=[
                MediaFile(file_id="emby:1", path=first_url, name="a", size=100, data_source="emby", quality_score=50),
                MediaFile(file_id="emby:2", path=first_url, name="b", size=100, data_source="emby", quality_score=60),
            ],
        ),
        DuplicateGroup(
            group_id="raw-b",
            media_title="Movie 2160p",
            media_id="",
            media_type="movie",
            file_count=2,
            total_size=400,
            reclaimable_size=200,
            files=[
                MediaFile(file_id="emby:3", path=second_url, name="c", size=200, data_source="emby", quality_score=80),
                MediaFile(file_id="emby:4", path=second_url, name="d", size=200, data_source="emby", quality_score=90),
            ],
        ),
    ]

    catalog_rows = [
        SimpleNamespace(strm_path=str(first_strm.resolve()), poster_path=str(poster_path.resolve())),
        SimpleNamespace(strm_path=str(second_strm.resolve()), poster_path=str(poster_path.resolve())),
    ]

    class _Builder:
        async def rebuild(self) -> list[Any]:
            return catalog_rows

    class _Resolver:
        async def resolve(self, file: MediaFile, *, task_id: str | None = None) -> MediaProvenance:
            del task_id
            strm_path = first_strm if file.file_id in {"emby:1", "emby:2"} else second_strm
            return MediaProvenance(
                data_source="emby",
                strm_path=str(strm_path.resolve()),
                playback_identity=None,
                cloud115_file_id=None,
                cloud115_parent_cid=None,
                emby_item_id=file.file_id.split(":", 1)[1],
                ownership="unresolved",
            )

    captured: dict[str, Any] = {}

    class _ScanStore:
        async def save(self, result: Any) -> Any:
            captured["history"] = result.groups
            return result

    class _IndexService:
        async def replace_task_snapshot(self, task_id: str, snapshot: Any) -> None:
            captured["task_id"] = task_id
            captured["index"] = snapshot

    class _TaskStore:
        async def get_task(self, task_id: str) -> Any:
            return SimpleNamespace(task_id=task_id, completed_at="2026-08-17T00:00:00+00:00")

    scanner = SimpleNamespace(
        _task_store=_TaskStore(),
        _strm_catalog_builder=_Builder(),
        _provenance_resolver=_Resolver(),
    )
    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: _ScanStore())
    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    await scanner_finalize._persist_scan_history(
        scanner,
        "task-materialized",
        SimpleNamespace(target="all"),
        groups,
        total_groups=2,
        total_files=4,
        total_reclaimable=300,
        total_scanned=4,
    )

    indexed = captured["index"]
    assert len(indexed) == 1
    assert indexed[0].media_id == "tmdb:667717"
    assert indexed[0].file_count == 4
    assert indexed[0].recommended_file_id == "emby:4"
    assert indexed[0].poster_path == str(poster_path.resolve())
    assert {file.provenance.strm_path for file in indexed[0].files} == {
        str(first_strm.resolve()),
        str(second_strm.resolve()),
    }
    assert captured["history"] == indexed


@pytest.mark.asyncio
async def test_run_scan_publishes_materialized_groups_and_summary_to_task_store(monkeypatch: pytest.MonkeyPatch) -> None:
    first = MediaFile(file_id="emby:1", path="/media/Movie.a.mkv", name="a", size=100, data_source="emby", quality_score=50)
    second = MediaFile(file_id="emby:2", path="/media/Movie.b.mkv", name="b", size=200, data_source="emby", quality_score=90)
    raw_groups = [
        DuplicateGroup(
            group_id="raw-a",
            media_title="Movie",
            media_id="tmdb:42",
            media_type="movie",
            file_count=1,
            total_size=100,
            reclaimable_size=0,
            files=[first],
        ),
        DuplicateGroup(
            group_id="raw-b",
            media_title="Movie",
            media_id="tmdb:42",
            media_type="movie",
            file_count=1,
            total_size=200,
            reclaimable_size=0,
            files=[second],
        ),
    ]
    collect_module = scanner_finalize._scanner_collect_module()
    grouping_module = scanner_finalize._scanner_grouping_module()

    async def _collect(*_args: Any, **_kwargs: Any) -> tuple[list[MediaFile], None]:
        return [first, second], None

    async def _group(*_args: Any, **_kwargs: Any) -> list[DuplicateGroup]:
        return raw_groups

    async def _update(*_args: Any, **_kwargs: Any) -> None:
        return None

    class _ScanStore:
        async def save(self, result: Any) -> Any:
            return result

    class _IndexService:
        async def replace_task_snapshot(self, task_id: str, groups: Any) -> None:
            del task_id, groups

    monkeypatch.setattr(collect_module, "collect_files", _collect)
    monkeypatch.setattr(collect_module, "update_incremental_state", _update)
    monkeypatch.setattr(grouping_module, "group_duplicates", _group)
    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: _ScanStore())
    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    task_store = TaskStore()
    task = await task_store.create_task(scan_target="all")
    scanner = SimpleNamespace(
        _task_store=task_store,
        _running_tasks={task.task_id: object()},
        _cancel_flags={},
        _pause_flags={task.task_id: False},
        _pause_events={task.task_id: SimpleNamespace(set=lambda: None)},
        _scan_stats={task.task_id: {}},
    )

    await scanner_finalize.run_scan(scanner, task.task_id, SimpleNamespace(target="all", incremental=False))

    stored_groups = await task_store.get_results(task.task_id)
    stored_task = await task_store.get_task(task.task_id)
    assert stored_groups is not None
    assert len(stored_groups) == 1
    assert stored_groups[0].file_count == 2
    assert stored_task is not None
    assert stored_task.duplicate_groups == 1
    assert stored_task.duplicate_files == 2
    assert stored_task.reclaimable_size == 100
