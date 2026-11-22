from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models import DuplicateGroup, MediaFile
from services.dedup.services.index_service import IndexService
from services.dedup.stores.result_index_store import ResultIndexStore


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _install_index_service(monkeypatch, db_path: Path) -> ResultIndexStore:
    store = ResultIndexStore(db_path=db_path)
    monkeypatch.setattr(dedup_module, "get_index_service", lambda: IndexService(result_store=store), raising=False)
    return store


def _seed_index(monkeypatch, tmp_path: Path, groups: list[DuplicateGroup], *, task_id: str = "task-1") -> None:
    store = _install_index_service(monkeypatch, tmp_path / "scan_history.db")
    _run(store.replace_task_snapshot(task_id, groups))


def test_groups_list_returns_stable_load_failed_when_index_read_raises(monkeypatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user

    class _IndexService:
        async def list_groups(self, **_kwargs: Any) -> Any:
            raise OSError("index unreadable")

    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups?task_id=task-123")

    assert resp.status_code == 500
    payload = resp.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.groups.load_failed"


def test_group_detail_returns_stable_load_failed_when_index_read_raises(monkeypatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user

    class _IndexService:
        async def get_group_detail(self, *_args: Any, **_kwargs: Any) -> Any:
            raise OSError("index unreadable")

    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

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

    class _IndexService:
        async def list_groups(self, *, task_id: str | None, **_kwargs: Any) -> Any:
            calls.append(task_id)
            raise AssertionError("blank task_id must be rejected before index access")

    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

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

    class _IndexService:
        async def get_group_detail(self, task_id: str | None, *_args: Any, **_kwargs: Any) -> Any:
            calls.append(task_id)
            raise AssertionError("blank task_id must be rejected before index access")

    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups/group-1?task_id=")

    assert resp.status_code == 400
    payload = resp.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.invalid_task_id"
    assert calls == []


def test_groups_list_strips_task_id_before_index_lookup(monkeypatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    seen: dict[str, str | None] = {}

    class _IndexService:
        async def list_groups(self, **kwargs: Any) -> dict[str, Any]:
            task_id = kwargs["task_id"]
            seen["task_id"] = task_id
            return {
                "groups": [],
                "total_count": 0,
                "page": 1,
                "page_size": 20,
                "total_pages": 0,
                "sort_by": "reclaimable_size",
                "sort_order": "desc",
                "filters": {"media_type": None, "match_type": None, "path_filter": None},
                "index_status": "stale",
                "task_id": task_id,
                "snapshot_summary": {"groups": 0, "files": 0, "reclaimable_size": 0, "by_media_type": {}},
            }

    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups?task_id=%20task-123%20")

    assert resp.status_code == 200
    assert seen["task_id"] == "task-123"


def test_groups_list_returns_effective_latest_index_task_id_when_task_id_omitted(monkeypatch, tmp_path) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user

    _seed_index(
        monkeypatch,
        tmp_path,
        [
            DuplicateGroup(
                group_id="latest-group",
                media_title="Latest",
                media_id="tmdb:1",
                media_type="movie",
                file_count=1,
                total_size=100,
                reclaimable_size=0,
                recommended_file_id="f1",
                files=[MediaFile(file_id="f1", path="/latest.mkv", name="latest.mkv", size=100)],
            )
        ],
        task_id="latest-scan",
    )

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups")

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["data"]["index_status"] == "ready"
    assert payload["data"]["task_id"] == "latest-scan"


def test_groups_list_treats_series_media_type_filter_as_tv_alias(monkeypatch, tmp_path) -> None:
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

    _seed_index(monkeypatch, tmp_path, groups)

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups?task_id=task-1&media_type=series")

    assert resp.status_code == 200
    payload = resp.json()
    assert [group["group_id"] for group in payload["data"]["groups"]] == ["tv-group"]
    assert payload["data"]["filters"]["media_type"] == "series"


def test_groups_list_treats_similarity_match_type_filter_as_similar_alias(monkeypatch, tmp_path) -> None:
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

    _seed_index(monkeypatch, tmp_path, groups)

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups?task_id=task-1&match_type=similarity")

    assert resp.status_code == 200
    payload = resp.json()
    assert [group["group_id"] for group in payload["data"]["groups"]] == ["similar-group"]
    assert payload["data"]["filters"]["match_type"] == "similarity"


def test_group_detail_strips_task_id_before_index_lookup(monkeypatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    seen: dict[str, str | None] = {}

    class _IndexService:
        async def get_group_detail(self, task_id: str | None, group_id: str, **_kwargs: Any) -> Any:
            seen["task_id"] = task_id
            seen["group_id"] = group_id
            return None

    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    with TestClient(app) as client:
        resp = client.get("/admin/api/dedup/groups/group-1?task_id=%20task-123%20")

    assert resp.status_code == 404
    assert seen["task_id"] == "task-123"
    assert seen["group_id"] == "group-1"


def test_groups_api_uses_indexed_poster_and_raw_paths_without_strm_resolution(monkeypatch, tmp_path) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user

    playback_url = (
        "https://mh.dalax.de/shareVideoPlayUrl?"
        "shareCode=swz6gml3fwo&fileId=2783753643709431184&"
        "fileName=%E8%A5%BF%E6%B8%B8%E8%AE%B0%E4%B9%8B%E5%86%8D%E4%B8%96%E5%A6%96%E7%8E%8B%20%282021%29%20-%202160p.mp4"
    )
    media_dir = tmp_path / "shareEmby" / "动画" / "动画电影" / "西游记之再世妖王 (2021) [tmdbid=811634]"
    media_dir.mkdir(parents=True)
    strm_path = media_dir / "西游记之再世妖王.2021.2160p.mp4.strm"
    strm_path.write_text(playback_url, encoding="utf-8")
    poster_path = media_dir / "poster.jpg"
    poster_path.write_bytes(b"fake poster")
    monkeypatch.setenv("DEDUP_STRM_ROOTS", str(tmp_path))
    unmatched_url = playback_url.replace(
        "%E8%A5%BF%E6%B8%B8%E8%AE%B0%E4%B9%8B%E5%86%8D%E4%B8%96%E5%A6%96%E7%8E%8B%20%282021%29",
        "Other%20Movie%20%282022%29",
    )

    group = DuplicateGroup(
        group_id="group-strm",
        media_title="西游记之再世妖王 (2021) - 2160p",
        media_id="tmdb:811634",
        media_type="movie",
        match_type="media_id",
        file_count=2,
        total_size=200,
        reclaimable_size=100,
        recommended_file_id="f1",
        files=[
            MediaFile(file_id="f1", path=playback_url, name="shareVideoPlayUrl?fileName=x", size=100, is_recommended=True),
            MediaFile(file_id="f2", path=unmatched_url, name="shareVideoPlayUrl?fileName=y", size=100),
        ],
    )
    group.poster_path = str(poster_path)  # type: ignore[attr-defined]

    _seed_index(monkeypatch, tmp_path, [group])

    with TestClient(app) as client:
        list_resp = client.get("/admin/api/dedup/groups?task_id=task-1")
        detail_resp = client.get("/admin/api/dedup/groups/group-strm?task_id=task-1")
        poster_resp = client.get(list_resp.json()["data"]["groups"][0]["poster_url"])

    assert list_resp.status_code == 200
    list_group = list_resp.json()["data"]["groups"][0]
    assert list_group["poster_url"].startswith("/admin/api/dedup/poster?path=")
    assert poster_resp.status_code == 200
    assert poster_resp.content == b"fake poster"

    assert detail_resp.status_code == 200
    detail = detail_resp.json()["data"]
    assert detail["poster_url"] == list_group["poster_url"]
    assert detail["files"][0]["path"] == playback_url
    assert detail["files"][1]["path"] == unmatched_url


def test_groups_api_returns_pre_materialized_index_group_without_runtime_coalesce(monkeypatch, tmp_path) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    monkeypatch.setenv("DEDUP_STRM_ROOTS", str(tmp_path))

    deep_url = "https://mh.dalax.de/shareVideoPlayUrl?fileName=%E6%B7%B1%E6%B5%B7%20%282023%29%20-%202160p.mp4"
    deep_release_url = "https://mh.dalax.de/shareVideoPlayUrl?fileName=%E6%B7%B1%E6%B5%B7.Deep.Sea.2023.2160p.60FPS.WEB-DL.H265.AAC.mp4"
    media_dir = tmp_path / "shareEmby" / "动画" / "动画电影" / "深海 (2023) [tmdbid=667717]"
    media_dir.mkdir(parents=True)
    (media_dir / "深海.2023.2160p.mp4.strm").write_text(deep_url, encoding="utf-8")
    (media_dir / "深海.2023.2160p.H265.AAC.mp4.strm").write_text(deep_release_url, encoding="utf-8")
    (media_dir / "poster.jpg").write_bytes(b"poster")

    group = DuplicateGroup(
        group_id="merged-tmdb-667717",
        media_title="深海 (2023) - 2160p",
        media_id="tmdb:667717",
        media_type="movie",
        match_type="media_id",
        file_count=4,
        total_size=800,
        reclaimable_size=500,
        recommended_file_id="f3",
        best_score=90,
        worst_score=60,
        files=[
            MediaFile(file_id="f1", path=deep_url, name="a", size=200, quality_score=80),
            MediaFile(file_id="f2", path=deep_url + "&copy=1", name="b", size=100, quality_score=60),
            MediaFile(file_id="f3", path=deep_release_url, name="c", size=300, quality_score=90, is_recommended=True),
            MediaFile(file_id="f4", path=deep_release_url + "&copy=1", name="d", size=200, quality_score=70),
        ],
    )
    group.poster_path = str(media_dir / "poster.jpg")  # type: ignore[attr-defined]

    _seed_index(monkeypatch, tmp_path, [group])

    with TestClient(app) as client:
        list_resp = client.get("/admin/api/dedup/groups?task_id=task-1")
        list_payload = list_resp.json()["data"]
        detail_resp = client.get(f"/admin/api/dedup/groups/{list_payload['groups'][0]['group_id']}?task_id=task-1")

    assert list_resp.status_code == 200
    assert list_payload["total_count"] == 1
    merged = list_payload["groups"][0]
    assert merged["group_id"] == "merged-tmdb-667717"
    assert merged["media_id"] == "tmdb:667717"
    assert merged["file_count"] == 4
    assert merged["total_size"] == 800
    assert merged["reclaimable_size"] == 500
    assert merged["recommended_file_id"] == "f3"
    assert merged["poster_url"].startswith("/admin/api/dedup/poster?path=")

    assert detail_resp.status_code == 200
    detail = detail_resp.json()["data"]
    assert detail["group_id"] == merged["group_id"]
    assert [item["file_id"] for item in detail["files"]] == ["f1", "f2", "f3", "f4"]
    assert detail["files"][2]["is_recommended"] is True


def test_groups_api_does_not_merge_different_episodes_sharing_series_tmdbid(monkeypatch, tmp_path) -> None:
    """剧集的 tmdbid 是整部剧共用的。不同集数（S03E08 / S02E17 / S04E01）虽然解析到
    同一个 [tmdbid=NNN] 目录，绝不能被 coalesce 合并成一个假重复组——否则点清理会删掉
    不同的正片集数（数据丢失）。合并键必须带上 SxxExx，只有同一集不同画质才算重复。"""
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    monkeypatch.setenv("DEDUP_STRM_ROOTS", str(tmp_path))

    series_dir = tmp_path / "shareEmby" / "欧美剧" / "小谢尔顿 (2017) [tmdbid=71728]" / "Season 03"
    series_dir.mkdir(parents=True)
    s03e08_hd_url = "https://mh.dalax.de/shareVideoPlayUrl?fileName=%E5%B0%8F%E8%B0%A2%E5%B0%94%E9%A1%BF.2017.S03E08.1080p.mkv"
    s03e08_sd_url = "https://mh.dalax.de/shareVideoPlayUrl?fileName=%E5%B0%8F%E8%B0%A2%E5%B0%94%E9%A1%BF.2017.S03E08.mkv"
    s02e17_url = "https://mh.dalax.de/shareVideoPlayUrl?fileName=%E5%B0%8F%E8%B0%A2%E5%B0%94%E9%A1%BF.2017.S02E17.1080p.mkv"
    (series_dir / "小谢尔顿.2017.S03E08.1080p.mkv.strm").write_text(s03e08_hd_url, encoding="utf-8")
    (series_dir / "小谢尔顿.2017.S03E08.mkv.strm").write_text(s03e08_sd_url, encoding="utf-8")
    (series_dir / "小谢尔顿.2017.S02E17.1080p.mkv.strm").write_text(s02e17_url, encoding="utf-8")

    groups = [
        DuplicateGroup(
            group_id="s03e08-hd",
            media_title="小谢尔顿 (2017) - S03E08",
            media_id="tmdb:71728|S03E08",
            media_type="tv",
            match_type="similarity",
            file_count=2,
            total_size=300,
            reclaimable_size=100,
            recommended_file_id="a1",
            files=[
                MediaFile(file_id="a1", path=s03e08_hd_url, name="a", size=200, quality_score=80, is_recommended=True),
                MediaFile(file_id="a2", path=s03e08_sd_url, name="b", size=100, quality_score=60),
            ],
        ),
        DuplicateGroup(
            group_id="s02e17",
            media_title="小谢尔顿 (2017) - S02E17",
            media_id="tmdb:71728|S02E17",
            media_type="tv",
            match_type="similarity",
            file_count=1,
            total_size=100,
            reclaimable_size=0,
            recommended_file_id="b1",
            files=[
                MediaFile(file_id="b1", path=s02e17_url, name="c", size=100, quality_score=80, is_recommended=True),
            ],
        ),
    ]

    _seed_index(monkeypatch, tmp_path, groups)

    with TestClient(app) as client:
        list_resp = client.get("/admin/api/dedup/groups?task_id=task-1")

    assert list_resp.status_code == 200
    payload = list_resp.json()["data"]
    # 两个不同集数必须保持为两个独立组，不得合并成一个 3 文件的假重复组。
    assert payload["total_count"] == 2
    files_per_group = sorted(group["file_count"] for group in payload["groups"])
    assert files_per_group == [1, 2]
    # S03E08 的两个画质版本仍应在同一组内（真重复）。
    s03e08_group = next(group for group in payload["groups"] if group["file_count"] == 2)
    assert s03e08_group["media_id"] == "tmdb:71728|S03E08"
