from __future__ import annotations

from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models import DuplicateGroup, MediaFile


def test_groups_list_returns_stable_load_failed_when_scan_result_read_raises(monkeypatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user

    class _Scanner:
        async def get_duplicate_groups(self, task_id):  # noqa: ARG002
            raise OSError("scan result unreadable")

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups?task_id=task-123")

    assert resp.status_code == 500
    payload = resp.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.groups.load_failed"


def test_group_detail_returns_stable_load_failed_when_scan_result_read_raises(monkeypatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user

    class _Scanner:
        async def get_duplicate_groups(self, task_id):  # noqa: ARG002
            raise OSError("scan result unreadable")

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups/group-1?task_id=task-123")

    assert resp.status_code == 500
    payload = resp.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.groups.load_failed"


def test_groups_list_rejects_blank_task_id(monkeypatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    calls: list[str | None] = []

    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            calls.append(task_id)
            return []

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups?task_id=")

    assert resp.status_code == 400
    payload = resp.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.invalid_task_id"
    assert calls == []


def test_group_detail_rejects_blank_task_id(monkeypatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    calls: list[str | None] = []

    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            calls.append(task_id)
            return []

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups/group-1?task_id=")

    assert resp.status_code == 400
    payload = resp.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.invalid_task_id"
    assert calls == []


def test_groups_list_strips_task_id_before_scanner_lookup(monkeypatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    seen: dict[str, str | None] = {}

    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            seen["task_id"] = task_id
            return []

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups?task_id=%20task-123%20")

    assert resp.status_code == 200
    assert seen["task_id"] == "task-123"


def test_groups_list_treats_series_media_type_filter_as_tv_alias(monkeypatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    groups = [
        DuplicateGroup(
            group_id="tv-group",
            media_title="Show",
            media_id="tmdb:1",
            media_type="tv",
            match_type="media_id",
            file_count=2,
            total_size=200,
            reclaimable_size=100,
            files=[
                MediaFile(file_id="f1", path="/show/e1.mkv", name="e1.mkv", size=100),
                MediaFile(file_id="f2", path="/show/e1-copy.mkv", name="e1-copy.mkv", size=100),
            ],
        ),
        DuplicateGroup(
            group_id="movie-group",
            media_title="Movie",
            media_id="tmdb:2",
            media_type="movie",
            match_type="media_id",
            file_count=2,
            total_size=200,
            reclaimable_size=100,
            files=[
                MediaFile(file_id="m1", path="/movie/a.mkv", name="a.mkv", size=100),
                MediaFile(file_id="m2", path="/movie/b.mkv", name="b.mkv", size=100),
            ],
        ),
    ]

    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            assert task_id == "task-1"
            return groups

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups?task_id=task-1&media_type=series")

    assert resp.status_code == 200
    payload = resp.json()
    assert [group["group_id"] for group in payload["data"]["groups"]] == ["tv-group"]
    assert payload["data"]["filters"]["media_type"] == "series"


def test_groups_list_treats_similarity_match_type_filter_as_similar_alias(monkeypatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    groups = [
        DuplicateGroup(
            group_id="similar-group",
            media_title="Similar Movie",
            media_id="tmdb:3",
            media_type="movie",
            match_type="similar",
            file_count=2,
            total_size=200,
            reclaimable_size=100,
            files=[
                MediaFile(file_id="s1", path="/movie/similar-a.mkv", name="similar-a.mkv", size=100),
                MediaFile(file_id="s2", path="/movie/similar-b.mkv", name="similar-b.mkv", size=100),
            ],
        ),
        DuplicateGroup(
            group_id="media-id-group",
            media_title="Same ID",
            media_id="tmdb:4",
            media_type="movie",
            match_type="media_id",
            file_count=2,
            total_size=200,
            reclaimable_size=100,
            files=[
                MediaFile(file_id="m1", path="/movie/media-a.mkv", name="media-a.mkv", size=100),
                MediaFile(file_id="m2", path="/movie/media-b.mkv", name="media-b.mkv", size=100),
            ],
        ),
    ]

    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            assert task_id == "task-1"
            return groups

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups?task_id=task-1&match_type=similarity")

    assert resp.status_code == 200
    payload = resp.json()
    assert [group["group_id"] for group in payload["data"]["groups"]] == ["similar-group"]
    assert payload["data"]["filters"]["match_type"] == "similarity"


def test_group_detail_strips_task_id_before_scanner_lookup(monkeypatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    seen: dict[str, str | None] = {}

    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            seen["task_id"] = task_id
            return []

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups/group-1?task_id=%20task-123%20")

    assert resp.status_code == 404
    assert seen["task_id"] == "task-123"
