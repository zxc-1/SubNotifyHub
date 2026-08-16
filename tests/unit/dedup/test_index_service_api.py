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
