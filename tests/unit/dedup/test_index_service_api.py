from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api import groups as groups_api
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models.media import DuplicateGroup, MediaFile
from services.dedup.models.provenance import MediaProvenance
from services.dedup.models.scoring import ScoreBreakdown
from services.dedup.services.index_service import IndexService
from services.dedup.stores.result_index_store import ResultIndexStore


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app, raise_server_exceptions=False)


def _media_file(
    file_id: str,
    *,
    path: str,
    name: str | None = None,
    size: int = 100,
    quality_score: float = 0.0,
    resolution: str | None = None,
) -> MediaFile:
    return MediaFile(
        file_id=file_id,
        path=path,
        name=name or Path(path).name,
        size=size,
        quality_score=quality_score,
        resolution=resolution,
    )


def _group(group_id: str, *, files: list[MediaFile], recommended_file_id: str | None = None) -> DuplicateGroup:
    recommended = recommended_file_id or files[0].file_id
    return DuplicateGroup(
        group_id=group_id,
        media_title="Indexed Movie",
        media_id="tmdb:42",
        media_type="movie",
        match_type="media_id",
        file_count=len(files),
        total_size=sum(file.size for file in files),
        reclaimable_size=sum(file.size for file in files if file.file_id != recommended),
        files=files,
        recommended_file_id=recommended,
        best_score=max((file.quality_score for file in files), default=0.0),
        worst_score=min((file.quality_score for file in files), default=0.0),
        is_exact_duplicate=False,
    )


def _install_index_service(monkeypatch: pytest.MonkeyPatch, db_path: Path) -> ResultIndexStore:
    store = ResultIndexStore(db_path=db_path)
    monkeypatch.setattr(dedup_module, "get_index_service", lambda: IndexService(result_store=store), raising=False)
    return store


def test_groups_get_reads_sql_index_and_does_not_touch_scanner_or_strm_resolver(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    store = _install_index_service(monkeypatch, tmp_path / "scan_history.db")
    group = _group(
        "group-1",
        files=[
            _media_file("file-1", path="/library/keep.mkv", size=200, quality_score=0.9),
            _media_file("file-2", path="/library/drop.mkv", size=100, quality_score=0.1),
        ],
        recommended_file_id="file-1",
    )
    _run(store.replace_task_snapshot("task-1", [group]))

    def _fail_scanner() -> Any:
        raise AssertionError("groups GET must not call scanner when SQL index is available")

    monkeypatch.setattr(dedup_module, "get_media_scanner", _fail_scanner)
    monkeypatch.setattr(
        groups_api,
        "_strm_match_for_path",
        lambda _path: (_ for _ in ()).throw(AssertionError("groups GET must not invoke STRM resolver")),
    )

    with _make_client() as client:
        response = client.get("/admin/api/dedup/groups?task_id=task-1&sort_by=total_size&sort_order=desc")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["index_status"] == "ready"
    assert data["task_id"] == "task-1"
    assert data["total_count"] == 1
    assert data["groups"][0]["group_id"] == "group-1"
    assert data["groups"][0]["reclaimable_size"] == 100


def test_groups_get_building_index_returns_empty_without_scanner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    store = _install_index_service(monkeypatch, tmp_path / "scan_history.db")
    _run(store.mark_state("task-building", "building"))

    def _fail_scanner() -> Any:
        raise AssertionError("building index must fast-return without scanner")

    monkeypatch.setattr(dedup_module, "get_media_scanner", _fail_scanner)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/groups?task_id=task-building")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["index_status"] == "building"
    assert data["groups"] == []
    assert data["total_count"] == 0
    assert data["snapshot_summary"] == {"groups": 0, "files": 0, "reclaimable_size": 0, "by_media_type": {}}


def test_groups_get_snapshot_summary_counts_whole_snapshot_and_ignores_filters(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    store = _install_index_service(monkeypatch, tmp_path / "scan_history.db")
    movie = _group("movie-1", files=[_media_file("m1", path="/library/a.mkv", size=300), _media_file("m2", path="/library/b.mkv", size=100)])
    show = _group(
        "tv-1",
        files=[
            _media_file("t1", path="/library/show/S01E01.mkv", size=200),
            _media_file("t2", path="/library/show/S01E01.v2.mkv", size=50),
            _media_file("t3", path="/library/show/S01E01.v3.mkv", size=10),
        ],
    )
    show.media_type = "tv"
    show.media_id = "tmdb:7|S01E01"
    _run(store.replace_task_snapshot("task-1", [movie, show]))

    with _make_client() as client:
        response = client.get("/admin/api/dedup/groups?task_id=task-1&media_type=movie&page_size=1")

    assert response.status_code == 200
    data = response.json()["data"]
    assert [group["group_id"] for group in data["groups"]] == ["movie-1"]
    assert data["total_count"] == 1
    # 统计行与筛选 / 分页无关：两组、5 个文件、可释放 100 + 60。
    assert data["snapshot_summary"] == {"groups": 2, "files": 5, "reclaimable_size": 160, "by_media_type": {"movie": 1, "tv": 1}}


def test_groups_list_items_carry_version_files_like_detail(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """列表卡片不打开抽屉就要看出留哪个、删哪个：每组带上自己的文件，字段与组详情一致。"""
    store = _install_index_service(monkeypatch, tmp_path / "scan_history.db")
    group = _group(
        "group-1",
        files=[
            _media_file("file-1", path="/library/Movie.2160p.mkv", size=200, quality_score=0.9, resolution="2160p"),
            _media_file("file-2", path="/library/Movie.1080p.mkv", size=100, quality_score=0.4, resolution="1080p"),
        ],
        recommended_file_id="file-1",
    )
    _run(store.replace_task_snapshot("task-1", [group]))

    with _make_client() as client:
        listing = client.get("/admin/api/dedup/groups?task_id=task-1")
        detail = client.get("/admin/api/dedup/groups/group-1?task_id=task-1")

    assert listing.status_code == 200
    listed = listing.json()["data"]["groups"][0]["files"]
    assert listed == detail.json()["data"]["files"]
    assert [(f["file_id"], f["resolution"], f["is_recommended"]) for f in listed] == [("file-1", "2160p", True), ("file-2", "1080p", False)]


def test_groups_list_and_detail_carry_media_lookup_id_with_tv_hint(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """集号写成「第01集」的剧集组，扫描结果是裸 tmdb:<id> + movie；反查键要带上 |tv，不能被同号电影顶掉片名。"""
    store = _install_index_service(monkeypatch, tmp_path / "scan_history.db")
    movie = _group("movie-1", files=[_media_file("m1", path="/movies/沙丘2 (2024) {tmdb-42}/Dune.Part.Two.2024.2160p.mkv")])
    show = _group(
        "show-1",
        files=[
            _media_file("s1", path="/tv/庆余年 (2019) {tmdb-94029}/Season 1/庆余年 第01集.2160p.mkv"),
            _media_file("s2", path="/tv/庆余年 (2019) {tmdb-94029}/Season 1/庆余年 第01集.720p.mkv"),
        ],
    )
    show.media_id = "tmdb:94029"
    episode = _group("episode-1", files=[_media_file("e1", path="/tv/Show/Season 1/Show.S01E03.mkv")])
    episode.media_id = "tmdb:7|S01E03"
    episode.media_type = "tv"
    unknown = _group("unknown-1", files=[_media_file("u1", path="/library/clip.mkv")])
    unknown.media_id = ""
    _run(store.replace_task_snapshot("task-1", [movie, show, episode, unknown]))

    with _make_client() as client:
        listing = client.get("/admin/api/dedup/groups?task_id=task-1&page_size=10")
        detail = client.get("/admin/api/dedup/groups/show-1?task_id=task-1")

    assert listing.status_code == 200
    lookup_ids = {group["group_id"]: group["media_lookup_id"] for group in listing.json()["data"]["groups"]}
    assert lookup_ids == {"movie-1": "tmdb:42", "show-1": "tmdb:94029|tv", "episode-1": "tmdb:7|S01E03", "unknown-1": None}
    assert detail.status_code == 200
    assert detail.json()["data"]["media_lookup_id"] == "tmdb:94029|tv"


def test_file_recommend_persists_keep_choice_to_sql_index(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """「保留」选择必须写进 SQL 索引：组详情、列表和清理计划都读它，只改内存里的扫描结果副本等于没改。"""
    store = _install_index_service(monkeypatch, tmp_path / "scan_history.db")
    group = _group(
        "group-1",
        files=[
            _media_file("file-1", path="/library/keep.mkv", size=200, quality_score=0.9),
            _media_file("file-2", path="/library/other.mkv", size=150, quality_score=0.5),
        ],
        recommended_file_id="file-1",
    )
    _run(store.replace_task_snapshot("task-1", [group]))

    def _fail_file_ops() -> Any:
        raise AssertionError("recommend must write the SQL index instead of FileOpsService's in-memory results")

    monkeypatch.setattr(dedup_module, "get_file_ops_service", _fail_file_ops)

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-2/recommend?task_id=task-1")
        detail = client.get("/admin/api/dedup/groups/group-1?task_id=task-1").json()["data"]
        listing = client.get("/admin/api/dedup/groups?task_id=task-1").json()["data"]

    assert response.status_code == 200
    assert response.json()["data"] == {
        "file_id": "file-2",
        "group_id": "group-1",
        "old_recommended_id": "file-1",
        "new_reclaimable_size": 200,
        "message": "已设为推荐版本",
    }
    assert detail["recommended_file_id"] == "file-2"
    assert detail["reclaimable_size"] == 200
    assert {f["file_id"]: f["is_recommended"] for f in detail["files"]} == {"file-1": False, "file-2": True}
    assert listing["groups"][0]["recommended_file_id"] == "file-2"
    assert listing["snapshot_summary"]["reclaimable_size"] == 200
    # 清理计划靠 IndexService.get_file 的 is_recommended 拦下保留版本
    service = IndexService(result_store=store)
    assert _run(service.get_file("task-1", "file-2")).is_recommended is True
    assert _run(service.get_file("task-1", "file-1")).is_recommended is False


def test_file_recommend_returns_404_for_unknown_file_or_unready_snapshot(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    store = _install_index_service(monkeypatch, tmp_path / "scan_history.db")
    group = _group("group-1", files=[_media_file("file-1", path="/library/a.mkv"), _media_file("file-2", path="/library/b.mkv")])
    _run(store.replace_task_snapshot("task-1", [group]))
    _run(store.mark_state("task-2", "building"))

    with _make_client() as client:
        missing = client.post("/admin/api/dedup/files/file-missing/recommend?task_id=task-1")
        building = client.post("/admin/api/dedup/files/file-2/recommend?task_id=task-2")

    for response in (missing, building):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "dedup.files.not_found"


def test_file_detail_get_reads_sql_index_without_file_ops(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    store = _install_index_service(monkeypatch, tmp_path / "scan_history.db")
    group = _group(
        "group-1",
        files=[
            _media_file("file-1", path="/library/keep.mkv", size=200, quality_score=0.9, resolution="2160p"),
            _media_file("file-2", path="/library/drop.mkv", size=100, quality_score=0.1, resolution="1080p"),
        ],
        recommended_file_id="file-1",
    )
    _run(store.replace_task_snapshot("task-1", [group]))

    def _fail_file_ops() -> Any:
        raise AssertionError("files GET must read SQL index instead of FileOpsService")

    monkeypatch.setattr(dedup_module, "get_file_ops_service", _fail_file_ops)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/files/file-1?task_id=task-1")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["file_id"] == "file-1"
    assert data["path"] == "/library/keep.mkv"
    assert data["resolution"] == "2160p"
    assert data["quality_score"] == 0.9
    assert data["is_recommended"] is True
    assert data["group_id"] == "group-1"
    assert data["group_title"] == "Indexed Movie"


def test_index_service_get_file_restores_payload_parent_id_provenance_and_score_breakdown(tmp_path: Path) -> None:
    store = ResultIndexStore(db_path=tmp_path / "scan_history.db")
    service = IndexService(result_store=store)
    expected_breakdown = ScoreBreakdown(total=0.95, details={"quality": 0.95})
    expected_provenance = MediaProvenance(
        data_source="emby",
        strm_path="/library/Movie/keep.strm",
        playback_identity="acct-1:42",
        cloud115_file_id="42",
        cloud115_parent_cid=991,
        emby_item_id="emby-9",
        ownership="owned",
    )
    keep_file = MediaFile(
        file_id="file-2",
        path="/library/Movie/keep.strm",
        name="keep.strm",
        size=200,
        sha1="B" * 40,
        pick_code="pick-2",
        file_status="modified",
        resolution="2160p",
        quality_score=0.95,
        score_breakdown=expected_breakdown,
        is_recommended=True,
        data_source="emby",
        parent_id=991,
        provenance=expected_provenance.to_dict(),  # type: ignore[arg-type]
    )
    group = _group(
        "group-1",
        files=[keep_file, _media_file("file-1", path="/library/Movie/drop.mkv", size=100, quality_score=0.2)],
        recommended_file_id="file-2",
    )
    _run(store.replace_task_snapshot("task-1", [group]))

    restored = _run(service.get_file("task-1", "file-2"))

    assert isinstance(restored, MediaFile)
    assert restored.file_id == "file-2"
    assert restored.parent_id == 991
    assert restored.pick_code == "pick-2"
    assert restored.file_status == "modified"
    assert restored.resolution == "2160p"
    assert restored.quality_score == 0.95
    assert restored.is_recommended is True
    assert restored.score_breakdown == expected_breakdown
    assert restored.provenance == expected_provenance


def test_index_service_group_detail_prefers_materialized_strm_path(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    store = ResultIndexStore(db_path)
    service = IndexService(result_store=store)
    strm_path = str((tmp_path / "Movie.mkv.strm").resolve())
    file = MediaFile(
        file_id="emby:1",
        path="https://media.example/play?fileId=42",
        name="Movie.mkv",
        size=100,
        data_source="emby",
        provenance=MediaProvenance(
            data_source="emby",
            strm_path=strm_path,
            playback_identity=":42",
            cloud115_file_id=None,
            cloud115_parent_cid=None,
            emby_item_id="1",
            ownership="unresolved",
        ),
    )
    group = _group("group-strm", files=[file])
    _run(store.replace_task_snapshot("task-strm", [group]))

    detail = _run(service.get_group_detail("task-strm", "group-strm", api_prefix="/admin/api/dedup"))

    assert detail is not None
    assert detail["files"][0]["path"] == strm_path


def test_index_service_failed_state_is_not_reported_as_empty_results(tmp_path: Path) -> None:
    store = ResultIndexStore(tmp_path / "scan_history.db")
    service = IndexService(result_store=store)
    _run(store.mark_state("task-failed", "failed", error_code="build_failed"))

    with pytest.raises(RuntimeError, match="task-failed"):
        _run(
            service.list_groups(
                task_id="task-failed",
                page=1,
                page_size=20,
                sort_by="reclaimable_size",
                sort_order="desc",
                media_type=None,
                match_type=None,
                path_filter=None,
                api_prefix="/admin/api/dedup",
            )
        )


def test_index_service_marks_legacy_115_rows_without_identity_as_unresolved(tmp_path: Path) -> None:
    store = ResultIndexStore(db_path=tmp_path / "scan_history.db")
    service = IndexService(result_store=store)
    legacy_file = MediaFile(
        file_id="42",
        path="/115/Movie.mkv",
        name="Movie.mkv",
        size=200,
        data_source="115",
        parent_id=7,
    )
    _run(store.replace_task_snapshot("task-legacy", [_group("group-1", files=[legacy_file])]))

    restored = _run(service.get_file("task-legacy", "42"))

    assert isinstance(restored, MediaFile)
    assert restored.provenance is not None
    assert restored.provenance.ownership == "unresolved"
    assert restored.provenance.verified_account_identity is None


def test_index_service_mark_file_cleaned_delegates_to_result_store() -> None:
    calls: list[tuple[str | None, str, str]] = []

    class _ResultStore:
        async def mark_file_cleaned(self, task_id: str | None, file_id: str, *, plan_id: str) -> None:
            calls.append((task_id, file_id, plan_id))

    service = IndexService(result_store=_ResultStore())  # type: ignore[arg-type]

    _run(service.mark_file_cleaned("task-1", "file-2", plan_id="plan-1"))

    assert calls == [("task-1", "file-2", "plan-1")]


@pytest.mark.asyncio
async def test_scanner_finalize_persists_result_index_after_scan_history(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.dedup.services import scanner_finalize

    calls: list[str] = []
    groups = [_group("group-1", files=[_media_file("file-1", path="/library/one.mkv")])]

    class _ScanStore:
        async def save(self, result: Any) -> Any:
            calls.append(f"history:{result.task_id}:{len(result.groups)}")
            return result

    class _IndexService:
        async def replace_task_snapshot(self, task_id: str, snapshot: Any) -> None:
            calls.append(f"index:{task_id}:{len(snapshot)}")

    class _TaskStore:
        async def get_task(self, task_id: str) -> Any:
            return SimpleNamespace(task_id=task_id, completed_at="2026-08-17T00:00:00+00:00")

    scanner = SimpleNamespace(_task_store=_TaskStore())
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

    assert calls == ["history:task-1:1", "index:task-1:1"]
