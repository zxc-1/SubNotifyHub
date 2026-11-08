"""入库监控日志的派生字段与按结果筛选。

- ``media_lookup_id``：从路径里的 tmdbid 标签取（剧集取剧本身的 id），供 POST /groups/media 反查海报片名。
  Emby 给单集的 ProviderIds.Tmdb 是这一集自己的 id，不能拿去查剧，所以剧集没有标签时不反查。
- ``decided_by``：auto（策略自动处理）/ manual（页面上手动处理）/ None（还没处理），
  取代前端按 action_taken 字符串猜；用真实写入路径验证，不手写字符串。
- ``GET /monitor/logs?result=...``：先按结果过滤再截断，total_count 是截断前的数量。
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models import MonitorConfig, MonitorLog
from services.dedup.services.group_media_enrichment import path_media_lookup_id
from services.dedup.services.ingest_monitor import IngestMonitor, monitor_log_decided_by


def _run(coro: Any) -> Any:
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _ago(**delta: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).replace(microsecond=0).isoformat()


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


@pytest.mark.parametrize(
    ("path", "provider_tmdb_id", "expected"),
    [
        # 剧集：取剧目录的标签，忽略单集自己的 ProviderIds.Tmdb
        ("/volume1/剧集/漫长的季节 (2023) [tmdbid=219972]/Season 1/漫长的季节 - S01E12.mkv", "4205531", "tmdb:219972|tv"),
        ("/tv/庆余年 (2019) {tmdb-94029}/第一季/庆余年 第01集.mkv", "999", "tmdb:94029|tv"),
        # 电影：Emby / Plex / Jellyfin 三种标签写法；集合目录与影片目录都带标签时取离文件最近的
        ("/volume1/电影/沙丘2 (2024) [tmdbid=693134]/沙丘2 (2024) - 2160p.mkv", "693134", "tmdb:693134"),
        ("/movies/Dune Part Two (2024) {tmdb-693134}/Dune.Part.Two.2024.2160p.mkv", None, "tmdb:693134"),
        ("/movies/Dune Part Two (2024) [tmdbid-693134]/Dune.Part.Two.2024.2160p.mkv", None, "tmdb:693134"),
        ("/movies/沙丘 合集 [tmdbid=726871]/沙丘2 (2024) [tmdbid=693134]/Dune.2.mkv", None, "tmdb:693134"),
        # 电影没标签：用 Emby 给的 ProviderIds.Tmdb（裸 id 或已带 tmdb: 前缀）
        ("/movies/让子弹飞 (2010)/让子弹飞.2010.1080p.mkv", "51533", "tmdb:51533"),
        ("/movies/让子弹飞 (2010)/让子弹飞.2010.1080p.mkv", "tmdb:51533", "tmdb:51533"),
        # 剧集没标签：单集 id 查不到剧，不反查
        ("/tv/漫长的季节/Season 1/漫长的季节 - S01E12.mkv", "4205531", None),
        # 不是 TMDB 数字 id、或路径为空（认不出是不是剧集）：不反查
        ("/movies/让子弹飞 (2010)/让子弹飞.mkv", "tt1533117", None),
        ("", "51533", None),
        ("", None, None),
    ],
)
def test_path_media_lookup_id_takes_series_tag_for_episodes(path: str, provider_tmdb_id: str | None, expected: str | None) -> None:
    assert path_media_lookup_id(path, provider_tmdb_id=provider_tmdb_id) == expected


class _Scorer:
    """4K 文件 90 分，其余 60 分：新版是否更好由文件名决定。"""

    def score(self, media_file: Any) -> tuple[float, dict[str, float]]:
        return (90.0 if "2160p" in media_file.path else 60.0), {}


def _event(item_id: str, path: str) -> dict[str, Any]:
    return {"Item": {"Id": item_id, "Name": path.rsplit("/", 1)[-1], "Path": path, "ProviderIds": {"Tmdb": "693134"}}}


@pytest.mark.asyncio
@pytest.mark.parametrize(("strategy", "expected_result"), [("merge", "merged"), ("keep_best", "kept_new")])
async def test_auto_strategies_are_decided_by_auto(strategy: str, expected_result: str) -> None:
    monitor = IngestMonitor(scorer=_Scorer())
    monitor._config = MonitorConfig(enabled=True, strategy=strategy)

    await monitor.on_media_added(_event("old", "/movies/Dune/Dune.1080p.mkv"))
    await monitor.on_media_added(_event("new", "/movies/Dune/Dune.2160p.mkv"))

    log = monitor._logs[-1]
    assert log.result == expected_result
    assert monitor_log_decided_by(log) == "auto"


@pytest.mark.asyncio
async def test_auto_strategy_keeping_existing_is_decided_by_auto() -> None:
    monitor = IngestMonitor(scorer=_Scorer())
    monitor._config = MonitorConfig(enabled=True, strategy="merge")

    await monitor.on_media_added(_event("old", "/movies/Dune/Dune.2160p.mkv"))
    await monitor.on_media_added(_event("new", "/movies/Dune/Dune.1080p.mkv"))

    log = monitor._logs[-1]
    assert log.result == "kept_existing"
    assert monitor_log_decided_by(log) == "auto"


@pytest.mark.asyncio
@pytest.mark.parametrize("strategy", ["pending", "notify"])
async def test_undecided_logs_have_no_decider(strategy: str) -> None:
    monitor = IngestMonitor(scorer=_Scorer())
    monitor._config = MonitorConfig(enabled=True, strategy=strategy)

    await monitor.on_media_added(_event("old", "/movies/Dune/Dune.1080p.mkv"))
    await monitor.on_media_added(_event("new", "/movies/Dune/Dune.2160p.mkv"))

    assert monitor_log_decided_by(monitor._logs[-1]) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["merge_versions", "keep_new", "keep_old", "ignore_log"])
async def test_manual_actions_are_decided_by_manual(action: str) -> None:
    monitor = IngestMonitor(scorer=_Scorer())
    monitor._config = MonitorConfig(enabled=True, strategy="pending")
    await monitor.on_media_added(_event("old", "/movies/Dune/Dune.1080p.mkv"))
    await monitor.on_media_added(_event("new", "/movies/Dune/Dune.2160p.mkv"))
    log_id = monitor._logs[-1].log_id

    result = await getattr(monitor, action)(log_id)

    assert result.success is True
    assert monitor_log_decided_by(monitor._logs[-1]) == "manual"


def _log(log_id: str, result: str, timestamp: str, **extra: Any) -> MonitorLog:
    return MonitorLog(
        log_id=log_id,
        timestamp=timestamp,
        file_path=extra.pop("file_path", f"/movies/{log_id}.mkv"),
        file_name=f"{log_id}.mkv",
        result=result,  # type: ignore[arg-type]
        **extra,
    )


def _result_monitor() -> IngestMonitor:
    monitor = IngestMonitor()
    monitor._logs = [
        _log("p-old", "pending", _ago(days=40)),
        _log("p1", "pending", _ago(hours=1)),
        _log("d1", "detected", _ago(hours=2)),
        _log("p2", "pending", _ago(hours=3)),
        _log("m1", "merged", _ago(hours=4), action_taken="merged"),
        _log("i1", "ignored", _ago(days=3), action_taken="ignore"),
    ]
    return monitor


def test_monitor_logs_result_filter_applies_before_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", _result_monitor)

    with _make_client() as client:
        pending = client.get("/admin/api/dedup/monitor/logs?result=pending&limit=2")
        handled = client.get("/admin/api/dedup/monitor/logs?result=merged&result=ignored&result=detected&limit=50")
        recent_pending = client.get("/admin/api/dedup/monitor/logs?result=pending&range=24h")

    assert pending.status_code == 200, pending.text
    # 待确认不限时间窗：40 天前的也要算进 total（截断前的数量）
    assert [log["log_id"] for log in pending.json()["data"]["logs"]] == ["p1", "p2"]
    assert pending.json()["data"]["total_count"] == 3
    assert [log["log_id"] for log in handled.json()["data"]["logs"]] == ["d1", "m1", "i1"]
    assert handled.json()["data"]["total_count"] == 3
    assert [log["log_id"] for log in recent_pending.json()["data"]["logs"]] == ["p1", "p2"]
    assert recent_pending.json()["data"]["total_count"] == 2


@pytest.mark.parametrize("bad", ["done", "PENDING", ""])
def test_monitor_logs_rejects_unknown_result(bad: str, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    class _Monitor:
        async def get_log_page(self, *args: object, **kwargs: object):
            calls.append((args, kwargs))
            return [], 0

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: _Monitor())

    with _make_client() as client:
        response = client.get(f"/admin/api/dedup/monitor/logs?result=pending&result={bad}")

    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "dedup.monitor.invalid_result"
    assert calls == []


def _fields_monitor() -> IngestMonitor:
    monitor = IngestMonitor()
    monitor._logs = [
        _log(
            "ep",
            "pending",
            _ago(hours=1),
            file_path="/volume1/剧集/漫长的季节 (2023) [tmdbid=219972]/Season 1/漫长的季节 - S01E12.mkv",
            media_id="4205531",
            action_taken="pending",
        ),
        _log("mv", "merged", _ago(hours=2), file_path="/volume1/电影/沙丘2 (2024) [tmdbid=693134]/沙丘2.mkv", media_id="693134", action_taken="merged"),
        _log("kept", "kept_new", _ago(hours=3), media_id="51533", action_taken="keep_new"),
    ]
    return monitor


def test_monitor_log_endpoints_carry_lookup_id_and_decider(monkeypatch: pytest.MonkeyPatch) -> None:
    monitor = _fields_monitor()
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: monitor)

    with _make_client() as client:
        listing = client.get("/admin/api/dedup/monitor/logs?limit=10")
        pending = client.get("/admin/api/dedup/monitor/logs/pending")
        detail = client.get("/admin/api/dedup/monitor/logs/ep")

    assert listing.status_code == 200, listing.text
    by_id = {log["log_id"]: log for log in listing.json()["data"]["logs"]}
    assert {k: (v["media_lookup_id"], v["decided_by"]) for k, v in by_id.items()} == {
        "ep": ("tmdb:219972|tv", None),
        "mv": ("tmdb:693134", "auto"),
        "kept": ("tmdb:51533", "manual"),
    }
    assert pending.json()["data"]["items"][0]["media_lookup_id"] == "tmdb:219972|tv"
    assert pending.json()["data"]["items"][0]["decided_by"] is None
    assert detail.json()["data"]["media_lookup_id"] == "tmdb:219972|tv"
    assert detail.json()["data"]["decided_by"] is None
