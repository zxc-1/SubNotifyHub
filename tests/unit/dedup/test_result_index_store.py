from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any

import aiosqlite
import pytest

from services.dedup.models.index import GroupPageQuery
from services.dedup.models.media import DuplicateGroup, MediaFile
from services.dedup.stores.result_index_store import ResultIndexStore
from services.dedup.stores.scan_store import ScanStore


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _columns(db_path: Path, table: str) -> set[str]:
    with sqlite3.connect(db_path) as conn:
        return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _sqlite_object_names(db_path: Path, object_type: str) -> set[str]:
    with sqlite3.connect(db_path) as conn:
        return {str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master WHERE type = ?", (object_type,)).fetchall()}


def _count_rows(db_path: Path, table: str, *, task_id: str) -> int:
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE task_id = ?", (task_id,)).fetchone()
    return int(row[0])


def _seed_legacy_index_schema(db_path: Path) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE strm_catalog (
                strm_path TEXT PRIMARY KEY,
                target_url TEXT NOT NULL DEFAULT '',
                playback_identity TEXT NOT NULL DEFAULT '',
                cloud115_file_id TEXT,
                cloud115_parent_cid INTEGER,
                ownership_hint TEXT NOT NULL DEFAULT '',
                media_key TEXT NOT NULL DEFAULT '',
                loose_key TEXT NOT NULL DEFAULT '',
                poster_path TEXT,
                mtime_ns INTEGER,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                indexed_at TEXT NOT NULL
            );
            CREATE TABLE dedup_result_groups (
                task_id TEXT NOT NULL,
                group_id TEXT NOT NULL,
                media_title TEXT NOT NULL DEFAULT '',
                media_id TEXT NOT NULL DEFAULT '',
                media_type TEXT NOT NULL DEFAULT 'movie',
                match_type TEXT NOT NULL DEFAULT 'media_id',
                file_count INTEGER NOT NULL DEFAULT 0,
                total_size INTEGER NOT NULL DEFAULT 0,
                reclaimable_size INTEGER NOT NULL DEFAULT 0,
                recommended_file_id TEXT NOT NULL DEFAULT '',
                best_score REAL NOT NULL DEFAULT 0,
                worst_score REAL NOT NULL DEFAULT 0,
                poster_path TEXT,
                payload_json TEXT NOT NULL DEFAULT '{}',
                PRIMARY KEY (task_id, group_id)
            );
            CREATE TABLE dedup_result_files (
                task_id TEXT NOT NULL,
                group_id TEXT NOT NULL,
                file_id TEXT NOT NULL,
                path TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL DEFAULT '',
                size_bytes INTEGER NOT NULL DEFAULT 0,
                data_source TEXT NOT NULL DEFAULT '115',
                is_recommended INTEGER NOT NULL DEFAULT 0,
                sha1 TEXT,
                payload_json TEXT NOT NULL DEFAULT '{}',
                PRIMARY KEY (task_id, file_id)
            );
            CREATE TABLE dedup_index_state (
                task_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                started_at TEXT,
                built_at TEXT,
                group_count INTEGER NOT NULL DEFAULT 0,
                file_count INTEGER NOT NULL DEFAULT 0,
                error_code TEXT NOT NULL DEFAULT '',
                error_message TEXT NOT NULL DEFAULT ''
            );
            """
        )
        conn.commit()


def _media_file(
    file_id: str,
    *,
    path: str,
    name: str | None = None,
    size: Any = 100,
    data_source: str = "115",
    sha1: str | None = None,
    quality_score: float = 0.0,
    parent_cid: int | None = None,
    provenance: dict[str, object] | None = None,
) -> MediaFile:
    media_file = MediaFile(
        file_id=file_id,
        path=path,
        name=name or Path(path).name,
        size=size,  # type: ignore[arg-type]
        sha1=sha1,
        data_source=data_source,  # type: ignore[arg-type]
        quality_score=quality_score,
    )
    if parent_cid is not None:
        media_file.parent_cid = parent_cid  # type: ignore[attr-defined]
    if provenance is not None:
        media_file.provenance = provenance  # type: ignore[attr-defined]
    return media_file


def _group(
    group_id: str,
    *,
    media_title: str,
    files: list[MediaFile],
    media_id: str = "tmdb:100",
    media_type: str = "movie",
    match_type: str = "media_id",
    recommended_file_id: str | None = None,
    reclaimable_size: int = 100,
    total_size: int | None = None,
    best_score: float = 1.0,
    worst_score: float = 0.0,
) -> DuplicateGroup:
    recommended = recommended_file_id or files[0].file_id
    return DuplicateGroup(
        group_id=group_id,
        media_title=media_title,
        media_id=media_id,
        media_type=media_type,  # type: ignore[arg-type]
        match_type=match_type,  # type: ignore[arg-type]
        file_count=len(files),
        total_size=total_size if total_size is not None else sum(int(f.size) for f in files),
        reclaimable_size=reclaimable_size,
        files=files,
        recommended_file_id=recommended,
        best_score=best_score,
        worst_score=worst_score,
        is_exact_duplicate=match_type == "sha1",
    )


def _query(
    *,
    task_id: str | None = "task-1",
    page: int = 1,
    page_size: int = 20,
    sort_by: Any = "reclaimable_size",
    sort_order: Any = "desc",
    media_type: str | None = None,
    match_type: str | None = None,
    path_filter: str | None = None,
) -> GroupPageQuery:
    return GroupPageQuery(
        task_id=task_id,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
        media_type=media_type,
        match_type=match_type,
        path_filter=path_filter,
    )


def test_result_index_store_migrates_legacy_schema_idempotently(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    _seed_legacy_index_schema(db_path)
    store = ResultIndexStore(db_path=db_path)

    state = _run(store.state(None))
    first_files_columns = _columns(db_path, "dedup_result_files")
    first_catalog_columns = _columns(db_path, "strm_catalog")
    _run(store.state(None))
    second_files_columns = _columns(db_path, "dedup_result_files")
    second_catalog_columns = _columns(db_path, "strm_catalog")

    assert state.status == "stale"
    assert {"parent_cid", "provenance_json"}.issubset(first_files_columns)
    assert "verified_account_identity" in first_catalog_columns
    assert first_files_columns == second_files_columns
    assert first_catalog_columns == second_catalog_columns


def test_scan_store_initializes_result_index_schema_tables_and_indexes(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    store = ScanStore(str(db_path))

    _run(store.list_history())

    assert {"strm_catalog", "dedup_result_groups", "dedup_result_files", "dedup_index_state"}.issubset(_sqlite_object_names(db_path, "table"))
    assert {
        "idx_strm_catalog_identity",
        "idx_strm_catalog_media_key",
        "idx_dedup_groups_sort",
        "idx_dedup_groups_media",
        "idx_dedup_files_path",
    }.issubset(_sqlite_object_names(db_path, "index"))


def test_replace_task_snapshot_round_trips_payload_parent_cid_and_provenance(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    store = ResultIndexStore(db_path=db_path)
    keep_file = _media_file(
        "file-2",
        path="/library/Movie/keep.mkv",
        size=200,
        sha1="B" * 40,
        quality_score=0.95,
        parent_cid=991,
        provenance={"source": "openlist", "account": "acct-1"},
    )
    duplicate_file = _media_file("file-1", path="/library/Movie/duplicate.mkv", size=100, sha1=None, quality_score=0.2)
    group = _group(
        "group-1",
        media_title="Movie",
        files=[keep_file, duplicate_file],
        recommended_file_id="file-2",
        reclaimable_size=100,
        total_size=300,
        best_score=0.95,
        worst_score=0.2,
    )

    _run(store.replace_task_snapshot("task-1", [group]))

    state = _run(store.state("task-1"))
    page = _run(store.list_groups(_query(task_id="task-1")))
    detail = _run(store.get_group("task-1", "group-1"))
    indexed_file = _run(store.get_file("task-1", "file-2"))

    assert state.status == "ready"
    assert state.group_count == 1
    assert state.file_count == 2
    assert page.index_status == "ready"
    assert page.total_count == 1
    assert [item.group_id for item in page.items] == ["group-1"]
    assert detail is not None
    assert [file.file_id for file in detail.files] == ["file-1", "file-2"]
    assert json.loads(detail.group.payload_json) == {"is_exact_duplicate": False}
    assert indexed_file is not None
    assert indexed_file.parent_cid == 991
    assert indexed_file.provenance == {"source": "openlist", "account": "acct-1"}
    assert "provenance" not in json.loads(indexed_file.payload_json)
    assert "parent_cid" not in json.loads(indexed_file.payload_json)

    with sqlite3.connect(db_path) as conn:
        raw = conn.execute(
            "SELECT parent_cid, provenance_json FROM dedup_result_files WHERE task_id = ? AND file_id = ?",
            ("task-1", "file-2"),
        ).fetchone()
    assert raw[0] == 991
    assert json.loads(raw[1]) == {"account": "acct-1", "source": "openlist"}


def test_replace_task_snapshot_persists_media_file_parent_id_in_parent_cid_column(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    store = ResultIndexStore(db_path=db_path)
    file = MediaFile(
        file_id="42",
        path="/library/Movie.mkv",
        name="Movie.mkv",
        size=100,
        data_source="115",
        parent_id=991,
    )

    _run(store.replace_task_snapshot("task-parent-id", [_group("group-1", media_title="Movie", files=[file])]))

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT parent_cid, payload_json FROM dedup_result_files WHERE task_id = ? AND file_id = ?",
            ("task-parent-id", "42"),
        ).fetchone()

    assert row[0] == 991
    assert "parent_id" not in json.loads(row[1])


def test_list_groups_sorts_and_paginates_with_whitelisted_score_diff(tmp_path: Path) -> None:
    store = ResultIndexStore(db_path=tmp_path / "scan_history.db")
    groups = [
        _group("a", media_title="A", files=[_media_file("a1", path="/a.mkv")], best_score=0.6, worst_score=0.2, reclaimable_size=10),
        _group("b", media_title="B", files=[_media_file("b1", path="/b.mkv")], best_score=0.95, worst_score=0.05, reclaimable_size=20),
        _group("c", media_title="C", files=[_media_file("c1", path="/c.mkv")], best_score=0.3, worst_score=0.2, reclaimable_size=30),
    ]
    _run(store.replace_task_snapshot("task-1", groups))

    page = _run(store.list_groups(_query(page=2, page_size=1, sort_by="score_diff", sort_order="desc")))

    assert page.total_count == 3
    assert page.total_pages == 3
    assert page.page == 2
    assert [item.group_id for item in page.items] == ["a"]


def test_list_groups_filters_by_file_path_and_rejects_unsafe_query_values(tmp_path: Path) -> None:
    store = ResultIndexStore(db_path=tmp_path / "scan_history.db")
    groups = [
        _group("movie", media_title="Movie", files=[_media_file("m1", path="/media/movies/one.mkv")], reclaimable_size=10),
        _group(
            "series",
            media_title="Series",
            media_type="tv",
            match_type="similar",
            files=[_media_file("s1", path="/media/series/s01e01.mkv")],
            reclaimable_size=20,
        ),
    ]
    _run(store.replace_task_snapshot("task-1", groups))

    filtered = _run(store.list_groups(_query(path_filter="/SERIES/", media_type="series", match_type="similarity", sort_by="total_size", sort_order="asc")))

    assert [item.group_id for item in filtered.items] == ["series"]

    for invalid_query in (
        _query(page=0),
        _query(page_size=0),
        _query(page_size=101),
        _query(sort_by="reclaimable_size; DROP TABLE dedup_result_groups"),
        _query(sort_order="DESC; DROP"),
    ):
        with pytest.raises(ValueError):
            _run(store.list_groups(invalid_query))


@pytest.mark.parametrize(
    ("include_second_duplicate", "expected_group_present", "expected_file_count", "expected_total_size", "expected_reclaimable_size"),
    [
        (True, True, 2, 280, 80),
        (False, False, 0, 0, 0),
    ],
)
def test_mark_file_cleaned_updates_or_deletes_ready_group(
    tmp_path: Path,
    include_second_duplicate: bool,
    expected_group_present: bool,
    expected_file_count: int,
    expected_total_size: int,
    expected_reclaimable_size: int,
) -> None:
    store = ResultIndexStore(db_path=tmp_path / "scan_history.db")
    keep_file = _media_file("file-keep", path="/library/Movie/keep.mkv", size=200, quality_score=0.95)
    cleaned_file = _media_file("file-cleaned", path="/library/Movie/cleaned.mkv", size=100, quality_score=0.2)
    files = [keep_file, cleaned_file]
    if include_second_duplicate:
        files.append(_media_file("file-other", path="/library/Movie/other.mkv", size=80, quality_score=0.4))
    group = _group(
        "group-1",
        media_title="Movie",
        files=files,
        recommended_file_id="file-keep",
        reclaimable_size=sum(int(file.size) for file in files if file.file_id != "file-keep"),
        total_size=sum(int(file.size) for file in files),
        best_score=max(float(file.quality_score) for file in files),
        worst_score=min(float(file.quality_score) for file in files),
    )
    _run(store.replace_task_snapshot("task-1", [group]))

    _run(store.mark_file_cleaned("task-1", "file-cleaned", plan_id="plan-1"))

    assert _run(store.get_file("task-1", "file-cleaned")) is None
    state = _run(store.state("task-1"))
    page = _run(store.list_groups(_query(task_id="task-1")))
    detail = _run(store.get_group("task-1", "group-1"))
    assert state.status == "ready"
    assert state.group_count == (1 if expected_group_present else 0)
    assert state.file_count == expected_file_count
    assert page.index_status == "ready"
    assert page.total_count == (1 if expected_group_present else 0)

    if not expected_group_present:
        assert detail is None
        assert page.items == []
        return

    assert detail is not None
    assert {file.file_id for file in detail.files} == {"file-keep", "file-other"}
    assert detail.group.file_count == expected_file_count
    assert detail.group.total_size == expected_total_size
    assert detail.group.reclaimable_size == expected_reclaimable_size
    assert detail.group.recommended_file_id == "file-keep"
    assert detail.group.best_score == pytest.approx(0.95)
    assert detail.group.worst_score == pytest.approx(0.4)


@pytest.mark.parametrize("status", ["building", "failed", "stale"])
def test_mark_file_cleaned_does_not_mutate_non_ready_snapshot(tmp_path: Path, status: str) -> None:
    store = ResultIndexStore(db_path=tmp_path / "scan_history.db")
    group = _group(
        "group-1",
        media_title="Movie",
        files=[
            _media_file("file-keep", path="/library/Movie/keep.mkv", size=200, quality_score=0.95),
            _media_file("file-cleaned", path="/library/Movie/cleaned.mkv", size=100, quality_score=0.2),
        ],
        recommended_file_id="file-keep",
        reclaimable_size=100,
        total_size=300,
        best_score=0.95,
        worst_score=0.2,
    )
    _run(store.replace_task_snapshot("task-1", [group]))
    _run(store.mark_state("task-1", status, error_code="build_failed"))
    before = _run(store.state("task-1"))

    _run(store.mark_file_cleaned("task-1", "file-cleaned", plan_id="plan-1"))

    assert _run(store.state("task-1")) == before
    assert _run(store.get_file("task-1", "file-cleaned")) is not None
    assert _run(store.get_group("task-1", "group-1")) is not None


def test_mark_file_cleaned_missing_file_does_not_rewrite_state(tmp_path: Path) -> None:
    store = ResultIndexStore(db_path=tmp_path / "scan_history.db")
    group = _group(
        "group-1",
        media_title="Movie",
        files=[
            _media_file("file-keep", path="/library/Movie/keep.mkv", size=200, quality_score=0.95),
            _media_file("file-other", path="/library/Movie/other.mkv", size=100, quality_score=0.2),
        ],
        recommended_file_id="file-keep",
        reclaimable_size=100,
        total_size=300,
        best_score=0.95,
        worst_score=0.2,
    )
    _run(store.replace_task_snapshot("task-1", [group]))
    before = _run(store.state("task-1"))

    _run(store.mark_file_cleaned("task-1", "file-missing", plan_id="plan-1"))

    assert _run(store.state("task-1")) == before
    detail = _run(store.get_group("task-1", "group-1"))
    assert detail is not None
    assert {file.file_id for file in detail.files} == {"file-keep", "file-other"}


def test_implicit_task_resolution_prefers_latest_ready_snapshot(tmp_path: Path) -> None:
    store = ResultIndexStore(db_path=tmp_path / "scan_history.db")
    ready_file = _media_file("file-ready", path="/library/ready.mkv", size=200, quality_score=0.9)
    _run(store.replace_task_snapshot("task-ready", [_group("ready", media_title="Ready", files=[ready_file])]))
    _run(store.mark_state("task-building", "building"))
    _run(store.mark_state("task-failed", "failed", error_code="build_failed"))

    latest_state = _run(store.state(None))
    implicit_page = _run(store.list_groups(_query(task_id=None)))
    implicit_file = _run(store.get_file(None, "file-ready"))
    explicit_building_state = _run(store.state("task-building"))
    explicit_failed_state = _run(store.state("task-failed"))

    assert latest_state.status == "ready"
    assert latest_state.task_id == "task-ready"
    assert implicit_page.task_id == "task-ready"
    assert implicit_page.index_status == "ready"
    assert implicit_file is not None
    assert implicit_file.task_id == "task-ready"
    assert explicit_building_state.status == "building"
    assert explicit_failed_state.status == "failed"


def test_replace_task_snapshot_rolls_back_failed_replace_and_marks_failed(tmp_path: Path) -> None:
    store = ResultIndexStore(db_path=tmp_path / "scan_history.db")
    good = _group("stable", media_title="Stable", files=[_media_file("stable-1", path="/stable.mkv", size=100)])
    bad = _group("bad", media_title="Bad", files=[_media_file("bad-1", path="/bad.mkv", size="not-an-int")], total_size=0)

    _run(store.replace_task_snapshot("task-rollback", [good]))

    with pytest.raises((TypeError, ValueError)):
        _run(store.replace_task_snapshot("task-rollback", [bad]))

    state = _run(store.state("task-rollback"))
    preserved = _run(store.get_group("task-rollback", "stable"))
    missing_bad = _run(store.get_group("task-rollback", "bad"))

    assert state.status == "failed"
    assert state.error_code
    assert preserved is not None
    assert missing_bad is None


def test_replace_task_snapshot_uses_external_connection_without_committing_it(tmp_path: Path) -> None:
    async def scenario() -> None:
        db_path = tmp_path / "scan_history.db"
        store = ResultIndexStore(db_path=db_path)
        group = _group(
            "shared",
            media_title="Shared",
            files=[_media_file("shared-1", path="/shared.mkv", size=123)],
            reclaimable_size=0,
            total_size=123,
        )

        async with aiosqlite.connect(db_path) as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("BEGIN")
            await store.replace_task_snapshot("task-shared", [group], connection=conn)
            state_cursor = await conn.execute(
                "SELECT status, group_count, file_count FROM dedup_index_state WHERE task_id = ?",
                ("task-shared",),
            )
            state_row = await state_cursor.fetchone()
            assert dict(state_row) == {"status": "ready", "group_count": 1, "file_count": 1}
            await conn.rollback()

        assert (await store.state("task-shared")).status == "stale"
        assert _count_rows(db_path, "dedup_result_groups", task_id="task-shared") == 0

    _run(scenario())
