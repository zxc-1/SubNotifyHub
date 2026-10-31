"""入库监控用 Emby 现有媒体库做比对基线。

新入库的版本要能和库里本来就有的同一部片子比，不能只认部署之后入库的文件。
只 mock 外部边界：Emby HTTP（core.http.get_http_client）与 Telegram 发送。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Optional

import pytest

from services.dedup.models import MediaFile, MonitorConfig
from services.dedup.services import ingest_monitor as ingest_monitor_module
from services.dedup.services import notifier as dedup_notifier_module
from services.dedup.services.notifier import DedupNotifier
from services.dedup.stores import config_store as config_store_module
from services.dedup.stores import monitor_log_store as monitor_log_store_module
from services.dedup.stores.config_store import ConfigStore
from services.dedup.stores.monitor_log_store import MonitorLogStore

GB = 1024**3
OLD_PATH = "/media/movies/Inception (2010)/Inception.2010.720p.WEB-DL.x264.mkv"
NEW_PATH = "/media/movies/Inception (2010)/Inception.2010.2160p.BluRay.REMUX.HEVC.mkv"
SHOW_DIR = "/media/tv/Game of Thrones (2011)/Season 01"


class _Resp:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> Any:
        return self._payload


class _FakeEmby:
    """Emby HTTP 外部边界：按预设返回 /Items，记录每次请求和最大并发。"""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.status_code = 200
        self.error: Optional[Exception] = None
        self.calls: list[dict[str, Any]] = []
        self._in_flight = 0
        self.max_in_flight = 0

    async def get(self, url: str, *, params: dict[str, Any], timeout: float) -> _Resp:
        self.calls.append({"url": url, "params": dict(params), "timeout": timeout})
        self._in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self._in_flight)
        try:
            await asyncio.sleep(0)
            if self.error is not None:
                raise self.error
            return _Resp({"Items": list(self.items), "TotalRecordCount": len(self.items)}, self.status_code)
        finally:
            self._in_flight -= 1


@pytest.fixture
def emby(monkeypatch: pytest.MonkeyPatch) -> _FakeEmby:
    import core.http as http_module
    from settings.runtime import reload_settings

    fake = _FakeEmby()

    async def _fake_get_http_client() -> _FakeEmby:
        return fake

    monkeypatch.setattr(http_module, "get_http_client", _fake_get_http_client)
    monkeypatch.setenv("EMBY_BASE_URL", "http://emby.local:8096")
    monkeypatch.setenv("EMBY_API_KEY", "emby-key")
    reload_settings()
    return fake


@pytest.fixture
def telegram_sent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Telegram 外部边界：只有用了这个夹具的测试才配置 TG 凭据，发送一律落到假实现。"""
    import notifier.telegram as telegram_package
    from settings.runtime import reload_settings

    sent: list[str] = []

    class _FakeTelegramNotifier:
        def __init__(self, settings: Any = None) -> None:
            self.settings = settings

        async def send(self, content: Any) -> None:
            sent.append(str(content.text))

    monkeypatch.setattr(telegram_package, "TelegramNotifier", _FakeTelegramNotifier)
    monkeypatch.setenv("TG_BOT_TOKEN", "123456:test-token")
    monkeypatch.setenv("TG_CHAT_ID", "42")
    reload_settings()
    return sent


@pytest.fixture
def production_monitor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """把生产单例用到的各个存储都指到 tmp_path，再让 get_ingest_monitor() 按生产路径构造。"""
    monkeypatch.setattr(config_store_module, "_config_store", ConfigStore(str(tmp_path / "config.json")))
    monkeypatch.setattr(monitor_log_store_module, "_monitor_log_store", MonitorLogStore(db_path=str(tmp_path / "monitor.db")))
    monkeypatch.setattr(dedup_notifier_module, "_notifier", DedupNotifier(str(tmp_path / "dedup_notify_config.json")))
    monkeypatch.setattr(ingest_monitor_module, "_ingest_monitor", None)

    async def _build() -> Any:
        instance = ingest_monitor_module.get_ingest_monitor()
        await instance.update_config(MonitorConfig(enabled=True, strategy="notify"))
        return instance

    return _build


def _movie_event(item_id: str, path: str, *, tmdb: Optional[str] = "27205", size: int = 2 * GB, name: str = "盗梦空间") -> dict[str, Any]:
    return {
        "Event": "library.new",
        "Item": {"Id": item_id, "Name": name, "Type": "Movie", "Path": path, "Size": size, "ProviderIds": {"Tmdb": tmdb} if tmdb else {}},
    }


def _emby_movie(item_id: str, path: str, *, tmdb: str = "27205", size: int = 2 * GB, item_type: str = "Movie") -> dict[str, Any]:
    return {
        "Id": item_id,
        "Name": "盗梦空间",
        "Type": item_type,
        "Path": path,
        "ProviderIds": {"Tmdb": tmdb},
        "MediaSources": [{"Id": f"src-{item_id}", "Path": path, "Size": size}],
    }


def _emby_episode(item_id: str, path: str, *, series_id: str = "series-1399", season: int = 1, episode: int = 1) -> dict[str, Any]:
    return {
        "Id": item_id,
        "Name": f"第 {episode} 集",
        "Type": "Episode",
        "Path": path,
        "SeriesId": series_id,
        "ParentIndexNumber": season,
        "IndexNumber": episode,
        "ProviderIds": {},
        "MediaSources": [{"Id": f"src-{item_id}", "Path": path, "Size": 3 * GB}],
    }


def _episode_event(item_id: str, path: str, *, episode: int = 1) -> dict[str, Any]:
    return {
        "Event": "library.new",
        "Item": {
            "Id": item_id,
            "Name": f"第 {episode} 集",
            "Type": "Episode",
            "Path": path,
            "Size": 3 * GB,
            "SeriesId": "series-1399",
            "ParentIndexNumber": 1,
            "IndexNumber": episode,
            "ProviderIds": {},
        },
    }


@pytest.mark.asyncio
async def test_new_version_is_compared_with_existing_library_copy(production_monitor: Any, emby: _FakeEmby, telegram_sent: list[str]) -> None:
    # 旧版本是部署前就在库里的，入库监控从没收到过它的事件。
    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-old", OLD_PATH), _emby_movie("emby-new", NEW_PATH, size=60 * GB)]

    match = await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB))

    assert match is not None
    assert match.existing_file.path == OLD_PATH
    assert match.new_score > match.existing_score > 0
    assert len(telegram_sent) == 1
    assert len(emby.calls) == 1
    call = emby.calls[0]
    assert call["url"] == "http://emby.local:8096/Items"
    assert call["params"]["AnyProviderIdEquals"] == "tmdb.27205"
    assert call["params"]["api_key"] == "emby-key"
    assert call["params"]["Limit"] <= 50
    assert call["timeout"] > 0


@pytest.mark.asyncio
async def test_library_copy_that_is_the_new_file_itself_is_not_a_duplicate(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-new", NEW_PATH)]

    assert await monitor.on_media_added(_movie_event("emby-new", NEW_PATH)) is None
    assert await monitor.get_logs() == []


@pytest.mark.asyncio
async def test_known_file_no_longer_in_library_is_not_reported(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-old", OLD_PATH)]
    await monitor.on_media_added(_movie_event("emby-old", OLD_PATH))

    # 用户删掉了旧版本（或 Radarr 升级时替换掉了它），库里现在只剩新文件。
    emby.items = [_emby_movie("emby-new", NEW_PATH, size=60 * GB)]
    assert await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB)) is None

    assert await monitor.get_logs() == []
    assert monitor._known_files["27205"].path == NEW_PATH


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["network", "http_401"])
async def test_lookup_failure_falls_back_to_known_files(production_monitor: Any, emby: _FakeEmby, failure: str) -> None:
    monitor = await production_monitor()
    if failure == "network":
        emby.error = OSError("emby unreachable")
    else:
        emby.status_code = 401

    await monitor.on_media_added(_movie_event("emby-old", OLD_PATH))
    match = await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB))

    assert len(emby.calls) == 2
    assert match is not None
    assert match.existing_file.path == OLD_PATH


@pytest.mark.asyncio
async def test_lookup_result_without_the_new_file_is_not_trusted(production_monitor: Any, emby: _FakeEmby) -> None:
    # 服务端没认过滤参数、返回了别的片子：查回来连新文件自己都没有，这次结果不当基线。
    monitor = await production_monitor()
    emby.items = [_emby_movie("other-1", "/media/movies/Other.A.mkv", tmdb="11"), _emby_movie("other-2", "/media/movies/Other.B.mkv", tmdb="12")]

    await monitor.on_media_added(_movie_event("emby-old", OLD_PATH))
    match = await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB))

    assert len(emby.calls) == 2
    assert match is not None
    assert match.existing_file.path == OLD_PATH


@pytest.mark.asyncio
async def test_lookup_ignores_items_of_other_kind_or_other_tmdb(production_monitor: Any, emby: _FakeEmby) -> None:
    # TMDB 的电影和剧集是两套编号：同号的剧不是这部电影的另一个版本。
    monitor = await production_monitor()
    emby.items = [
        _emby_movie("series-27205", "/media/tv/Some Show (2010)", item_type="Series"),
        _emby_movie("other-movie", "/media/movies/Other.mkv", tmdb="99999"),
        _emby_movie("emby-new", NEW_PATH),
    ]

    assert await monitor.on_media_added(_movie_event("emby-new", NEW_PATH)) is None
    assert await monitor.get_logs() == []
    assert len(emby.calls) == 1


@pytest.mark.asyncio
async def test_episode_baseline_matches_same_episode_only(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.items = [
        _emby_episode("e1-720", f"{SHOW_DIR}/S01E01.720p.WEB-DL.x264.mkv", episode=1),
        _emby_episode("e2-720", f"{SHOW_DIR}/S01E02.720p.WEB-DL.x264.mkv", episode=2),
        _emby_episode("e1-other-series", "/media/tv/Other/S01E01.mkv", series_id="series-other", episode=1),
        _emby_episode("e1-2160", f"{SHOW_DIR}/S01E01.2160p.BluRay.REMUX.HEVC.mkv", episode=1),
    ]

    match = await monitor.on_media_added(_episode_event("e1-2160", f"{SHOW_DIR}/S01E01.2160p.BluRay.REMUX.HEVC.mkv", episode=1))

    assert match is not None
    assert match.existing_file.path == f"{SHOW_DIR}/S01E01.720p.WEB-DL.x264.mkv"
    params = emby.calls[0]["params"]
    assert params["ParentId"] == "series-1399"
    assert params["IncludeItemTypes"] == "Episode"
    assert params["ParentIndexNumber"] == 1
    assert params["Limit"] <= 50


@pytest.mark.asyncio
async def test_movie_without_tmdb_id_skips_emby_lookup(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()

    await monitor.on_media_added(_movie_event("jav-1", "/media/av/SSIS-123/SSIS-123.mp4", tmdb=None, name="SSIS-123"))
    match = await monitor.on_media_added(_movie_event("jav-2", "/media/av/SSIS-123/SSIS-123-C.mp4", tmdb=None, name="SSIS-123"))

    assert emby.calls == []
    assert match is not None


@pytest.mark.asyncio
async def test_emby_lookups_are_serialized_across_concurrent_events(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    paths = [f"/media/movies/M{i}/M{i}.mkv" for i in range(5)]
    emby.items = [_emby_movie(f"m{i}", path, tmdb=str(1000 + i)) for i, path in enumerate(paths)]

    await asyncio.gather(*(monitor.on_media_added(_movie_event(f"m{i}", path, tmdb=str(1000 + i))) for i, path in enumerate(paths)))

    assert len(emby.calls) == 5
    assert emby.max_in_flight == 1


@pytest.mark.asyncio
async def test_concurrent_redelivery_with_library_baseline_logs_and_notifies_once(production_monitor: Any, emby: _FakeEmby, telegram_sent: list[str]) -> None:
    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-old", OLD_PATH), _emby_movie("emby-new", NEW_PATH, size=60 * GB)]
    event = _movie_event("emby-new", NEW_PATH, size=60 * GB)

    results = await asyncio.gather(monitor.on_media_added(event), monitor.on_media_added(dict(event)))

    assert sum(result is not None for result in results) == 1
    assert len(await monitor.get_logs()) == 1
    assert len(telegram_sent) == 1


def test_library_versions_keep_every_media_source_of_merged_item() -> None:
    from services.dedup.services.ingest_event_identity import event_identity
    from services.dedup.services.ingest_library_lookup import _matching_versions

    merged = _emby_movie("merged", OLD_PATH)
    merged["MediaSources"].append({"Id": "src-merged-4k", "Path": NEW_PATH, "Size": 60 * GB})
    identity = event_identity(_movie_event("emby-new", NEW_PATH))
    assert identity is not None

    versions = _matching_versions({"Items": [merged]}, identity)

    assert versions is not None
    assert [(file.path, file.size) for file in versions] == [(OLD_PATH, 2 * GB), (NEW_PATH, 60 * GB)]
    assert all(isinstance(file, MediaFile) and file.media_id == "27205" for file in versions)
