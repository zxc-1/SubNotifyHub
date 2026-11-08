"""入库监控用 Emby 现有媒体库做比对基线。

新入库的版本要能和库里本来就有的同一部片子比，不能只认部署之后入库的文件。
只 mock 外部边界：Emby HTTP（core.http.get_http_client）与 Telegram 发送。
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Optional

import pytest

from services.dedup.models import MediaFile, MonitorConfig
from services.dedup.services import ingest_library_lookup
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
    """Emby HTTP 外部边界，记录每次请求和最大并发。

    - 带 ``Ids`` 的请求是按条目 ID 回查：从 ``items`` 里按 Id 找（``detail_items`` 可覆盖返回内容；
      ``detail_sequence`` 依次给出每次回查的返回，模拟 Emby 刮削前后的两次查询）；
      其余是列表查询：服务端不认任何过滤参数（过滤全靠客户端校验），只按 ``paging`` 处理分页：
      ``honor`` 认 StartIndex / Limit，``ignore`` 一次返回全部，``repeat`` 认 Limit 但不认 StartIndex；
    - 带 ``SearchTerm`` 的列表查询在设置了 ``search_items`` 时返回它。
    """

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.search_items: Optional[list[dict[str, Any]]] = None
        self.detail_items: Optional[list[dict[str, Any]]] = None
        self.detail_sequence: list[list[dict[str, Any]]] = []
        self.status_code = 200
        self.detail_status = 200
        self.error: Optional[Exception] = None
        self.hang = False
        self.delay = 0.0
        self.paging = "honor"
        self.calls: list[dict[str, Any]] = []
        self._in_flight = 0
        self.max_in_flight = 0

    def series_lookups(self) -> list[dict[str, Any]]:
        """按剧集 Id 取剧集的 TMDB / TVDB ID（找别的媒体库里的同一部剧用）。"""
        return [call for call in self.calls if "Ids" in call["params"] and call["params"].get("Fields") == "ProviderIds,DisplayOrder"]

    def detail_calls(self) -> list[dict[str, Any]]:
        """按条目 ID 回查入库事件里缺的字段（不含 :meth:`series_lookups`）。"""
        return [call for call in self.calls if "Ids" in call["params"] and call not in self.series_lookups()]

    def season_calls(self) -> list[dict[str, Any]]:
        return [call for call in self.calls if call["url"].endswith("/Episodes")]

    def listing_calls(self) -> list[dict[str, Any]]:
        return [call for call in self.calls if "Ids" not in call["params"]]

    async def get(self, url: str, *, params: dict[str, Any], timeout: float) -> _Resp:
        self.calls.append({"url": url, "params": dict(params), "timeout": timeout})
        self._in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self._in_flight)
        try:
            await asyncio.sleep(self.delay)
            if self.hang:
                await asyncio.Event().wait()
            if self.error is not None:
                raise self.error
            if "Ids" in params:
                return self._detail(str(params["Ids"]))
            return self._listing(params)
        finally:
            self._in_flight -= 1

    def _detail(self, item_id: str) -> _Resp:
        if self.detail_sequence:
            found = list(self.detail_sequence.pop(0))
        elif self.detail_items is not None:
            found = list(self.detail_items)
        else:
            found = [item for item in self.items if str(item.get("Id")) == item_id]
        return _Resp({"Items": found, "TotalRecordCount": len(found)}, self.detail_status)

    def _listing(self, params: dict[str, Any]) -> _Resp:
        pool = self.search_items if "SearchTerm" in params and self.search_items is not None else self.items
        total = len(pool)
        if self.paging == "ignore" or "Limit" not in params:
            return _Resp({"Items": list(pool), "TotalRecordCount": total}, self.status_code)
        limit = int(params["Limit"])
        start = 0 if self.paging == "repeat" else int(params.get("StartIndex") or 0)
        return _Resp({"Items": list(pool[start : start + limit]), "TotalRecordCount": total}, self.status_code)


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
    # 熔断状态是进程内单例：每个用例从没失败过的 Emby 开始
    ingest_library_lookup.reset_lookup_breaker()
    return fake


@pytest.fixture(autouse=True)
def _fresh_warn_throttle() -> None:
    """biz.warn(reason=...) 按 reason 节流 30 秒；每个用例从干净的节流表开始，告警断言才不受用例顺序影响。"""
    from core.logging import _throttle_map

    _throttle_map.clear()


@pytest.fixture
def instant_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    """重查不真的等 30 秒 / 2 分钟 / 10 分钟，次数不变；查 Emby 的熔断计时照样走过这段时间。"""
    from services.dedup.services import ingest_event_retry

    elapsed = [0.0]

    async def _skip_wait(seconds: float) -> None:
        elapsed[0] += seconds

    monkeypatch.setattr(ingest_event_retry, "_backoff", _skip_wait)
    monkeypatch.setattr(ingest_library_lookup, "_monotonic", lambda: 1000.0 + elapsed[0])


def _warnings(caplog: pytest.LogCaptureFixture, marker: str) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.levelno >= logging.WARNING and marker in record.getMessage()]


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

    # 每个事件先按 TMDB ID 查，结果里没有新文件再按片名查一次；两次都没有新文件，才退回已知文件。
    assert [(call["params"].get("AnyProviderIdEquals"), call["params"].get("SearchTerm")) for call in emby.calls] == [
        ("tmdb.27205", None),
        (None, "盗梦空间"),
        ("tmdb.27205", None),
        (None, "盗梦空间"),
    ]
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
    # 按剧集的分季接口查这一季附近一段，不靠服务端不认的 MinIndexNumber / IndexNumber（Emby 4.9.3 实测）；
    # 另有一次按剧集 Id 取剧集信息（找别的媒体库里的同一部剧，这里没有）。
    assert len(emby.season_calls()) == 1
    assert [call["params"]["Ids"] for call in emby.series_lookups()] == ["series-1399"]
    assert len(emby.calls) == 2
    call = emby.season_calls()[0]
    assert call["url"] == "http://emby.local:8096/Shows/series-1399/Episodes"
    assert call["params"]["Season"] == 1
    assert call["params"]["StartIndex"] == 0
    assert call["params"]["Limit"] == ingest_library_lookup.EPISODE_WINDOW_SIZE
    assert call["params"]["api_key"] == "emby-key"
    assert "ParentIndexNumber" not in call["params"] and "MinIndexNumber" not in call["params"]


@pytest.mark.asyncio
async def test_movie_without_tmdb_id_uses_its_code_without_item_lookup(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()

    await monitor.on_media_added(_movie_event("jav-1", "/media/av/SSIS-123/SSIS-123.mp4", tmdb=None, name="SSIS-123"))
    match = await monitor.on_media_added(_movie_event("jav-2", "/media/av/SSIS-123/SSIS-123-C.mp4", tmdb=None, name="SSIS-123"))

    # 有番号就按番号判重：不按条目 ID 回查、不重查；媒体库基线按番号搜（这里搜不到，退回记住的已知文件）。
    assert emby.detail_calls() == []
    assert [call["params"].get("SearchTerm") for call in emby.listing_calls()] == ["SSIS-123", "SSIS-123"]
    assert match is not None
    assert monitor.pending_retry_count() == 0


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


# ---- 事件缺 Path / Size / 判重键时按条目 ID 回查 Emby 补全 ----


def _bare_new_item_event(item_id: str, item_type: str = "Movie") -> dict[str, Any]:
    """Emby 原生 library.new 只带了条目 ID 和类型：路径、大小、判重键都要回查。"""
    return {"Event": "library.new", "Item": {"Id": item_id, "Type": item_type}}


@pytest.mark.asyncio
async def test_event_without_path_and_size_is_completed_from_emby_by_item_id(production_monitor: Any, emby: _FakeEmby, telegram_sent: list[str]) -> None:
    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-old", OLD_PATH), _emby_movie("emby-new", NEW_PATH, size=60 * GB)]

    match = await monitor.on_media_added(_bare_new_item_event("emby-new"))

    assert match is not None
    assert (match.new_file.path, match.new_file.size) == (NEW_PATH, 60 * GB)
    assert match.existing_file.path == OLD_PATH
    assert len(telegram_sent) == 1
    # 先按条目 ID 回查一次（带超时），补出的 TMDB ID 再拿去查媒体库基线。
    detail, baseline = emby.calls
    assert detail["url"] == "http://emby.local:8096/Items"
    assert detail["params"]["Ids"] == "emby-new"
    assert detail["params"]["api_key"] == "emby-key"
    assert "Path" in detail["params"]["Fields"] and "MediaSources" in detail["params"]["Fields"]
    assert 0 < detail["timeout"] <= 10
    assert baseline["params"]["AnyProviderIdEquals"] == "tmdb.27205"


@pytest.mark.asyncio
async def test_episode_event_without_numbers_is_completed_before_matching(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.items = [
        _emby_episode("e1-720", f"{SHOW_DIR}/S01E01.720p.WEB-DL.x264.mkv", episode=1),
        _emby_episode("e2-720", f"{SHOW_DIR}/S01E02.720p.WEB-DL.x264.mkv", episode=2),
        _emby_episode("e1-2160", f"{SHOW_DIR}/S01E01.2160p.BluRay.REMUX.HEVC.mkv", episode=1),
    ]

    match = await monitor.on_media_added(_bare_new_item_event("e1-2160", "Episode"))

    assert match is not None
    assert match.new_file.path == f"{SHOW_DIR}/S01E01.2160p.BluRay.REMUX.HEVC.mkv"
    assert match.existing_file.path == f"{SHOW_DIR}/S01E01.720p.WEB-DL.x264.mkv"
    assert match.new_file.media_id == "ep:series-1399:S01E01"
    assert [call["url"] for call in emby.calls] == [
        "http://emby.local:8096/Items",
        "http://emby.local:8096/Shows/series-1399/Episodes",
        "http://emby.local:8096/Items",
    ]
    assert emby.calls[2] in emby.series_lookups()


@pytest.mark.asyncio
async def test_event_with_path_but_no_size_gets_size_from_emby(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-old", OLD_PATH), _emby_movie("emby-new", NEW_PATH, size=60 * GB)]
    event = _movie_event("emby-new", NEW_PATH)
    del event["Item"]["Size"]

    match = await monitor.on_media_added(event)

    assert match is not None
    assert match.new_file.size == 60 * GB
    assert match.existing_file.path == OLD_PATH
    assert len(emby.detail_calls()) == 1


@pytest.mark.asyncio
async def test_flat_payload_without_path_is_completed_by_item_id(production_monitor: Any, emby: _FakeEmby) -> None:
    # 插件 / 旧版通知把字段放在顶层（ItemId / ItemType），一样按条目 ID 回查。
    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-old", OLD_PATH), _emby_movie("emby-new", NEW_PATH, size=60 * GB)]

    match = await monitor.on_media_added({"NotificationType": "ItemAdded", "ItemId": "emby-new", "ItemType": "Movie", "ItemName": "盗梦空间"})

    assert match is not None
    assert (match.new_file.file_id, match.new_file.path) == ("emby-new", NEW_PATH)
    assert match.existing_file.path == OLD_PATH
    assert emby.detail_calls()[0]["params"]["Ids"] == "emby-new"


@pytest.mark.asyncio
async def test_complete_and_folder_events_send_no_item_lookup(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-new", NEW_PATH)]

    await monitor.on_media_added(_movie_event("emby-new", NEW_PATH))
    await monitor.on_media_added(_episode_event("e1", f"{SHOW_DIR}/S01E01.mkv"))
    await monitor.on_media_added({"Event": "library.new", "Item": {"Id": "series-1399", "Type": "Series", "Name": "权力的游戏"}})

    assert emby.detail_calls() == []


def _unconfigure_emby(monkeypatch: pytest.MonkeyPatch) -> None:
    from settings.runtime import reload_settings

    monkeypatch.delenv("EMBY_BASE_URL", raising=False)
    monkeypatch.delenv("EMBY_API_KEY", raising=False)
    reload_settings()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "detail_calls", "retried"),
    # 查不到 / 网络失败 / 5xx：Emby 多半还没入库完，按退避重查 3 次，第 4 次回查仍失败才跳过；
    # 没配置 Emby、事件里没有条目 ID：再查也没用，立刻跳过。
    [("network", 4, 3), ("http_500", 4, 3), ("not_found", 4, 3), ("other_item", 4, 3), ("emby_not_configured", 0, 0), ("no_item_id", 0, 0)],
)
async def test_item_lookup_failure_skips_event_and_explains_why(
    production_monitor: Any,
    emby: _FakeEmby,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    instant_retries: None,
    failure: str,
    detail_calls: int,
    retried: int,
) -> None:
    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-old", OLD_PATH), _emby_movie("emby-new", NEW_PATH, size=60 * GB)]
    event = _bare_new_item_event("emby-new")
    if failure == "network":
        emby.error = OSError("emby unreachable")
    elif failure == "http_500":
        emby.detail_status = 500
    elif failure == "not_found":
        emby.detail_items = []
    elif failure == "other_item":
        emby.detail_items = [_emby_movie("emby-old", OLD_PATH)]
    elif failure == "emby_not_configured":
        _unconfigure_emby(monkeypatch)
    else:
        del event["Item"]["Id"]
    caplog.set_level(logging.WARNING)

    assert await monitor.on_media_added(event) is None
    await monitor.wait_for_retries()

    assert await monitor.get_logs() == []
    assert len(emby.detail_calls()) == detail_calls
    assert emby.listing_calls() == []
    assert monitor.pending_retry_count() == 0
    # 重查期间不告警，次数用完只说一次。
    records = _warnings(caplog, "入库监控跳过")
    assert len(records) == 1
    assert "建议：" in records[0].getMessage()
    kv = getattr(records[0], "kv", {})
    assert kv.get("原因") and kv.get("建议") and "文件路径" in str(kv.get("缺少"))
    assert kv.get("已重查") == (f"{retried} 次" if retried else None)


@pytest.mark.asyncio
async def test_size_lookup_failure_still_checks_duplicates_and_explains_why(production_monitor: Any, emby: _FakeEmby, caplog: pytest.LogCaptureFixture) -> None:
    # 有路径就能判重：大小补不上只影响展示和版本排序，照常判重，但要说明原因。
    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-old", OLD_PATH), _emby_movie("emby-new", NEW_PATH, size=60 * GB)]
    emby.detail_status = 500
    event = _movie_event("emby-new", NEW_PATH)
    del event["Item"]["Size"]
    caplog.set_level(logging.WARNING)

    match = await monitor.on_media_added(event)

    assert match is not None
    assert match.new_file.size == 0
    assert match.existing_file.path == OLD_PATH
    # 只缺大小不重查：一次回查，照常判重。
    assert len(emby.detail_calls()) == 1
    assert monitor.pending_retry_count() == 0
    records = _warnings(caplog, "没补全")
    assert len(records) == 1
    assert "建议：" in records[0].getMessage()
    assert "文件大小" in str(getattr(records[0], "kv", {}).get("缺少"))
    assert _warnings(caplog, "入库监控跳过") == []


@pytest.mark.asyncio
async def test_hanging_item_lookup_times_out_and_skips(
    production_monitor: Any, emby: _FakeEmby, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, instant_retries: None
) -> None:
    from services.dedup.services import ingest_library_lookup

    monkeypatch.setattr(ingest_library_lookup, "LOOKUP_TIMEOUT_SECONDS", 0.05)
    monitor = await production_monitor()
    emby.hang = True
    caplog.set_level(logging.WARNING)

    assert await asyncio.wait_for(monitor.on_media_added(_bare_new_item_event("emby-new")), timeout=2.0) is None
    await asyncio.wait_for(monitor.wait_for_retries(), timeout=2.0)

    # 每次回查都按超时收尾：一次首查 + 3 次重查，没有挂着的请求。
    assert len(emby.detail_calls()) == 4
    assert emby._in_flight == 0
    records = _warnings(caplog, "入库监控跳过")
    assert len(records) == 1
    assert "超时" in str(getattr(records[0], "kv", {}).get("原因"))


@pytest.mark.asyncio
async def test_item_lookups_and_baseline_queries_are_serialized(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    paths = [f"/media/movies/M{i}/M{i}.mkv" for i in range(5)]
    emby.items = [_emby_movie(f"m{i}", path, tmdb=str(1000 + i)) for i, path in enumerate(paths)]

    await asyncio.gather(*(monitor.on_media_added(_bare_new_item_event(f"m{i}")) for i in range(5)))

    # 每个事件一次回查 + 一次基线查询，Emby 同一时刻最多一个请求。
    assert len(emby.detail_calls()) == 5
    assert len(emby.listing_calls()) == 5
    assert emby.max_in_flight == 1


@pytest.mark.asyncio
async def test_hanging_baseline_query_times_out_and_falls_back_to_known_files(
    production_monitor: Any, emby: _FakeEmby, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from services.dedup.services import ingest_library_lookup

    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-old", OLD_PATH)]
    await monitor.on_media_added(_movie_event("emby-old", OLD_PATH))
    monkeypatch.setattr(ingest_library_lookup, "LOOKUP_TIMEOUT_SECONDS", 0.05)
    emby.hang = True
    caplog.set_level(logging.WARNING)

    match = await asyncio.wait_for(monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB)), timeout=2.0)

    assert match is not None
    assert match.existing_file.path == OLD_PATH
    assert emby._in_flight == 0
    records = _warnings(caplog, "查询 Emby 现有版本失败")
    assert len(records) == 1
    assert "超时" in str(getattr(records[0], "kv", {}).get("原因"))


@pytest.mark.asyncio
async def test_season_paging_is_bounded_by_total_lookup_budget(
    production_monitor: Any, emby: _FakeEmby, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # 每页都不超时，但一页页慢慢回：整次基线查询有总时长上限，不让一个事件一直占着判重锁。
    from services.dedup.services import ingest_library_lookup

    monkeypatch.setattr(ingest_library_lookup, "LOOKUP_BUDGET_SECONDS", 0.3)
    monitor = await production_monitor()
    emby.delay = 0.2
    new_path = f"{SHOW_DIR}/S01E300.2160p.BluRay.REMUX.HEVC.mkv"
    emby.items = [*_season(1, 300), _emby_episode("e300-new", new_path, episode=300)]
    caplog.set_level(logging.WARNING)

    assert await asyncio.wait_for(monitor.on_media_added(_episode_event("e300-new", new_path, episode=300)), timeout=3.0) is None

    assert len(emby.calls) == 2
    assert emby._in_flight == 0
    assert len(_warnings(caplog, "查询 Emby 现有版本失败")) == 1


# ---- 剧集基线：按 /Shows/{SeriesId}/Episodes?Season=N 分页查，客户端按季集号核对 ----


def _season(first: int, last: int, *, season: int = 1, series_id: str = "series-1399") -> list[dict[str, Any]]:
    return [
        _emby_episode(f"s{season}e{n}", f"{SHOW_DIR}/S{season:02d}E{n:02d}.mkv", season=season, episode=n, series_id=series_id) for n in range(first, last + 1)
    ]


@pytest.mark.asyncio
async def test_episode_baseline_drops_other_seasons_when_server_ignores_season_filter(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    new_path = f"{SHOW_DIR}/S01E01.2160p.BluRay.REMUX.HEVC.mkv"
    emby.items = [_emby_episode("s2e1", "/media/tv/Game of Thrones (2011)/Season 02/S02E01.mkv", season=2, episode=1), _emby_episode("s1e1-new", new_path)]

    assert await monitor.on_media_added(_episode_event("s1e1-new", new_path)) is None
    assert await monitor.get_logs() == []


def _sorted_season_with(new_item: dict[str, Any], last: int) -> list[dict[str, Any]]:
    """真实 Emby 的分季列表按集号排序（2026-11-08 在 4.9.3 上实测 109 季全部单调）：新版本排在同集号旁边。"""
    items = _season(1, last)
    episode = int(new_item["IndexNumber"])
    return [*items[:episode], new_item, *items[episode:]]


@pytest.mark.asyncio
@pytest.mark.parametrize(("episode", "last"), [(140, 150), (1400, 2465), (3, 2465), (2465, 2465)])
async def test_episode_baseline_reads_one_window_around_the_episode(production_monitor: Any, emby: _FakeEmby, episode: int, last: int) -> None:
    # 服务端不认 MinIndexNumber / IndexNumber（4.9.3 实测）：按集号算出位置，只取附近一段，不翻整季。
    monitor = await production_monitor()
    new_path = f"{SHOW_DIR}/S01E{episode:02d}.2160p.BluRay.REMUX.HEVC.mkv"
    emby.items = _sorted_season_with(_emby_episode("new", new_path, episode=episode), last)

    match = await monitor.on_media_added(_episode_event("new", new_path, episode=episode))

    assert match is not None
    assert match.existing_file.path == f"{SHOW_DIR}/S01E{episode:02d}.mkv"
    calls = emby.season_calls()
    assert len(calls) == 1
    assert calls[0]["params"]["Season"] == 1
    assert calls[0]["params"]["StartIndex"] == max(0, episode - 1 - ingest_library_lookup.EPISODE_WINDOW_BEFORE)
    assert calls[0]["params"]["Limit"] == ingest_library_lookup.EPISODE_WINDOW_SIZE


@pytest.mark.asyncio
async def test_window_that_does_not_bracket_the_episode_falls_back_to_paging(production_monitor: Any, emby: _FakeEmby) -> None:
    # 集号前面缺了很多集（窗口里全是更大的集号）或列表没按集号排：窗口证明不了查全，退回整季翻页。
    monitor = await production_monitor()
    new_path = f"{SHOW_DIR}/S01E140.2160p.BluRay.REMUX.HEVC.mkv"
    emby.items = [*_season(1, 150), _emby_episode("e140-new", new_path, episode=140)]

    match = await monitor.on_media_added(_episode_event("e140-new", new_path, episode=140))

    assert match is not None
    assert match.existing_file.path == f"{SHOW_DIR}/S01E140.mkv"
    assert [call["params"]["StartIndex"] for call in emby.season_calls()] == [39, 0, 100]


@pytest.mark.parametrize(
    ("numbers", "start", "total", "covers"),
    [
        ([9, 10, 11], 5, 100, True),
        ([9, 10, 10], 5, 100, False),  # 窗口最后一条就是目标集：后面可能还有它的另一个版本
        ([10, 10, 11], 5, 100, False),  # 第一条就是目标集：前面可能还有
        ([12, 13], 5, 100, False),  # 整段都比目标大：目标在前面
        ([10, 10, 11], 0, 100, True),  # 从这一季开头取的
        ([9, 10, 10], 98, 100, True),  # 取到了这一季末尾
        ([9, 11, 10], 5, 100, False),  # 没按集号排
        ([], 5, 100, False),
    ],
)
def test_window_covers(numbers: list[int], start: int, total: int, covers: bool) -> None:
    items = [{"IndexNumber": number} for number in numbers]

    assert ingest_library_lookup._window_covers(items, start, total, 10) is covers


@pytest.mark.asyncio
async def test_failed_window_request_is_not_retried_by_paging(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    new_path = f"{SHOW_DIR}/S01E05.2160p.mkv"
    emby.items = _sorted_season_with(_emby_episode("new", new_path, episode=5), 10)
    emby.status_code = 500

    assert await monitor.on_media_added(_episode_event("new", new_path, episode=5)) is None

    assert len(emby.season_calls()) == 1


@pytest.mark.asyncio
async def test_whole_season_in_one_response_is_used_even_if_unsorted(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    new_path = f"{SHOW_DIR}/S01E05.2160p.mkv"
    emby.items = [*reversed(_season(1, 10)), _emby_episode("new", new_path, episode=5)]

    match = await monitor.on_media_added(_episode_event("new", new_path, episode=5))

    assert match is not None and match.existing_file.path == f"{SHOW_DIR}/S01E05.mkv"
    assert len(emby.season_calls()) == 1


@pytest.mark.asyncio
async def test_window_after_missing_episodes_falls_back_to_paging(production_monitor: Any, emby: _FakeEmby) -> None:
    # 这一季从第 400 集开始编号（续接上一季）：按集号算出的位置越过了整季，窗口为空，退回翻页。
    monitor = await production_monitor()
    new_path = f"{SHOW_DIR}/S01E450.2160p.mkv"
    emby.items = [*_season(400, 449), _emby_episode("e450-old", f"{SHOW_DIR}/S01E450.mkv", episode=450), _emby_episode("new", new_path, episode=450)]

    match = await monitor.on_media_added(_episode_event("new", new_path, episode=450))

    assert match is not None and match.existing_file.path == f"{SHOW_DIR}/S01E450.mkv"
    assert [call["params"]["StartIndex"] for call in emby.season_calls()] == [349, 0]


@pytest.mark.asyncio
async def test_episode_baseline_handles_server_that_ignores_paging(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.paging = "ignore"
    new_path = f"{SHOW_DIR}/S01E140.2160p.BluRay.REMUX.HEVC.mkv"
    emby.items = [*_season(1, 150), _emby_episode("e140-new", new_path, episode=140)]

    match = await monitor.on_media_added(_episode_event("e140-new", new_path, episode=140))

    assert match is not None
    assert match.existing_file.path == f"{SHOW_DIR}/S01E140.mkv"
    assert len(emby.season_calls()) == 1


@pytest.mark.asyncio
async def test_episode_baseline_beyond_page_cap_falls_back_and_explains_why(production_monitor: Any, emby: _FakeEmby, caplog: pytest.LogCaptureFixture) -> None:
    # 绝对集数编排的长篇动画一季上千集：查不全就不当基线，退回已知文件，并说明原因。
    monitor = await production_monitor()
    # 列表没按集号排（窗口证明不了查全），只能整季翻页，又超过了分页上限。
    new_path = f"{SHOW_DIR}/S01E600.2160p.BluRay.REMUX.HEVC.mkv"
    emby.items = [*reversed(_season(1, 600)), _emby_episode("e600-new", new_path, episode=600)]
    caplog.set_level(logging.WARNING)

    assert await monitor.on_media_added(_episode_event("e600-new", new_path, episode=600)) is None

    assert len(emby.season_calls()) == 1 + 5
    assert monitor._known_files["ep:series-1399:S01E600"].path == new_path
    records = _warnings(caplog, "没查全")
    assert len(records) == 1
    assert "建议：" in records[0].getMessage()


@pytest.mark.asyncio
async def test_episode_baseline_stops_when_server_repeats_the_same_page(production_monitor: Any, emby: _FakeEmby, caplog: pytest.LogCaptureFixture) -> None:
    monitor = await production_monitor()
    emby.paging = "repeat"
    new_path = f"{SHOW_DIR}/S01E300.2160p.BluRay.REMUX.HEVC.mkv"
    emby.items = _sorted_season_with(_emby_episode("e300-new", new_path, episode=300), 400)
    caplog.set_level(logging.WARNING)

    assert await monitor.on_media_added(_episode_event("e300-new", new_path, episode=300)) is None

    # 一段（总在第一页）夹不住第 300 集 → 整季分页，第二页和第一页一样 → 停下说明原因
    assert len(emby.season_calls()) == 3
    assert len(_warnings(caplog, "没查全")) == 1


# ---- 电影基线：TMDB ID 查询不可信时按片名再查一次，客户端按 TMDB ID 核对 ----


def _unrelated_movies(count: int) -> list[dict[str, Any]]:
    return [_emby_movie(f"other-{n}", f"/media/movies/Other {n}/Other.{n}.mkv", tmdb=str(500000 + n)) for n in range(count)]


@pytest.mark.asyncio
async def test_movie_baseline_falls_back_to_title_search_when_provider_filter_is_ignored(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.items = [*_unrelated_movies(60), _emby_movie("emby-old", OLD_PATH), _emby_movie("emby-new", NEW_PATH, size=60 * GB)]
    emby.search_items = [_emby_movie("emby-old", OLD_PATH), _emby_movie("emby-new", NEW_PATH, size=60 * GB), *_unrelated_movies(1)]

    match = await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB))

    assert match is not None
    assert match.existing_file.path == OLD_PATH
    provider_call, title_call = emby.calls
    assert provider_call["params"]["AnyProviderIdEquals"] == "tmdb.27205"
    assert title_call["params"]["SearchTerm"] == "盗梦空间"
    assert "AnyProviderIdEquals" not in title_call["params"]
    assert title_call["params"]["IncludeItemTypes"] == "Movie,Video"


@pytest.mark.asyncio
async def test_truncated_provider_page_is_not_trusted_as_the_whole_library(production_monitor: Any, emby: _FakeEmby) -> None:
    # 服务端没认 TMDB ID 过滤、新文件恰好落在第一页而旧版本在后面：不能当成"库里只有新文件"。
    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-new", NEW_PATH, size=60 * GB), *_unrelated_movies(60), _emby_movie("emby-old", OLD_PATH)]
    emby.search_items = [_emby_movie("emby-old", OLD_PATH), _emby_movie("emby-new", NEW_PATH, size=60 * GB)]

    match = await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB))

    assert match is not None
    assert match.existing_file.path == OLD_PATH
    assert len(emby.calls) == 2


# ---- Emby 还没刮削完：按退避重查 ----


def _unscraped_episode(item_id: str, path: str) -> dict[str, Any]:
    """library.new 推来时 Emby 还没刮削完：没有季集号、ProviderIds 是空列表。"""
    item = _emby_episode(item_id, path)
    item.update({"ParentIndexNumber": None, "IndexNumber": None, "ProviderIds": []})
    return item


def _unscraped_episode_event(item_id: str, path: str) -> dict[str, Any]:
    return {
        "Event": "library.new",
        "Item": {"Id": item_id, "Name": "S01E01", "Type": "Episode", "Path": path, "SeriesId": "series-1399", "ProviderIds": []},
    }


@pytest.mark.asyncio
async def test_unscraped_episode_is_retried_silently_until_emby_has_numbers(
    production_monitor: Any, emby: _FakeEmby, telegram_sent: list[str], caplog: pytest.LogCaptureFixture, instant_retries: None
) -> None:
    monitor = await production_monitor()
    old_path = f"{SHOW_DIR}/S01E01.720p.WEB-DL.x264.mkv"
    new_path = f"{SHOW_DIR}/S01E01.2160p.BluRay.REMUX.HEVC.mkv"
    emby.items = [_emby_episode("e1-720", old_path, episode=1), _emby_episode("e1-2160", new_path, episode=1)]
    emby.detail_sequence = [[_unscraped_episode("e1-2160", new_path)]]
    caplog.set_level(logging.WARNING)

    assert await monitor.on_media_added(_unscraped_episode_event("e1-2160", new_path)) is None
    await monitor.wait_for_retries()

    # 第一次回查还没有季集号：不告警、不判重，等下一次；第二次回查补上后照常判重、只通知一次。
    logs = await monitor.get_logs()
    assert [(log.file_path, log.duplicate_of) for log in logs] == [(new_path, old_path)]
    assert len(telegram_sent) == 1
    assert len(emby.detail_calls()) == 2
    assert monitor.pending_retry_count() == 0
    assert _warnings(caplog, "入库监控跳过") == []
    assert _warnings(caplog, "没补全") == []


@pytest.mark.asyncio
async def test_episode_still_without_numbers_after_all_retries_is_skipped_with_advice(
    production_monitor: Any, emby: _FakeEmby, telegram_sent: list[str], caplog: pytest.LogCaptureFixture, instant_retries: None
) -> None:
    monitor = await production_monitor()
    new_path = f"{SHOW_DIR}/S01E01.2160p.BluRay.REMUX.HEVC.mkv"
    emby.detail_items = [_unscraped_episode("e1-2160", new_path)]
    caplog.set_level(logging.WARNING)

    assert await monitor.on_media_added(_unscraped_episode_event("e1-2160", new_path)) is None
    await monitor.wait_for_retries()

    assert len(emby.detail_calls()) == 4
    assert emby.listing_calls() == []
    assert await monitor.get_logs() == []
    assert telegram_sent == []
    records = _warnings(caplog, "入库监控跳过")
    assert len(records) == 1
    assert "建议：" in records[0].getMessage()
    kv = getattr(records[0], "kv", {})
    assert "季号" in str(kv.get("缺少")) and "集号" in str(kv.get("缺少"))
    assert kv.get("已重查") == "3 次"
    assert kv.get("建议")


@pytest.mark.asyncio
async def test_movie_without_tmdb_or_code_is_retried_until_emby_matches_it(
    production_monitor: Any, emby: _FakeEmby, telegram_sent: list[str], caplog: pytest.LogCaptureFixture, instant_retries: None
) -> None:
    # 片名里没有番号，又还没匹配 TMDB：没有判重键，等 Emby 匹配上再查。
    monitor = await production_monitor()
    emby.items = [_emby_movie("emby-old", OLD_PATH), _emby_movie("emby-new", NEW_PATH, size=60 * GB)]
    unmatched = {**_emby_movie("emby-new", NEW_PATH, size=60 * GB), "ProviderIds": {}}
    emby.detail_sequence = [[unmatched]]
    caplog.set_level(logging.WARNING)

    assert await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, tmdb=None, size=60 * GB, name="Inception")) is None
    await monitor.wait_for_retries()

    logs = await monitor.get_logs()
    assert [(log.file_path, log.duplicate_of) for log in logs] == [(NEW_PATH, OLD_PATH)]
    assert len(telegram_sent) == 1
    assert len(emby.detail_calls()) == 2
    assert _warnings(caplog, "入库监控跳过") == []


@pytest.mark.asyncio
async def test_redelivery_replaces_the_waiting_retry_and_notifies_once(
    production_monitor: Any, emby: _FakeEmby, telegram_sent: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from services.dedup.services import ingest_event_retry

    gate = asyncio.Event()

    async def _gated_backoff(_seconds: float) -> None:
        await gate.wait()

    monkeypatch.setattr(ingest_event_retry, "_backoff", _gated_backoff)
    monitor = await production_monitor()
    old_path = f"{SHOW_DIR}/S01E01.720p.WEB-DL.x264.mkv"
    new_path = f"{SHOW_DIR}/S01E01.2160p.BluRay.REMUX.HEVC.mkv"
    emby.items = [_emby_episode("e1-720", old_path, episode=1), _emby_episode("e1-2160", new_path, episode=1)]
    emby.detail_sequence = [[_unscraped_episode("e1-2160", new_path)], [_unscraped_episode("e1-2160", new_path)]]
    event = _unscraped_episode_event("e1-2160", new_path)

    await monitor.on_media_added(event)
    assert monitor.pending_retry_count() == 1
    # Emby 重推同一条目：顶替还在等待的那一路，不会并行两路。
    await monitor.on_media_added(dict(event))
    assert monitor.pending_retry_count() == 1

    gate.set()
    await monitor.wait_for_retries()

    assert len(emby.detail_calls()) == 3
    assert len(await monitor.get_logs()) == 1
    assert len(telegram_sent) == 1
    assert monitor.pending_retry_count() == 0


@pytest.mark.asyncio
async def test_full_retry_queue_skips_the_event_and_explains_why(
    production_monitor: Any, emby: _FakeEmby, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from services.dedup.services import ingest_event_retry

    monkeypatch.setattr(ingest_event_retry, "MAX_PENDING_RETRIES", 1)
    monitor = await production_monitor()
    caplog.set_level(logging.WARNING)

    await monitor.on_media_added(_unscraped_episode_event("e1", f"{SHOW_DIR}/S01E01.mkv"))
    await monitor.on_media_added(_unscraped_episode_event("e2", f"{SHOW_DIR}/S01E02.mkv"))

    assert monitor.pending_retry_count() == 1
    records = _warnings(caplog, "入库监控跳过")
    assert len(records) == 1
    kv = getattr(records[0], "kv", {})
    assert kv.get("条目ID") == "e2"
    assert kv.get("原因") == "等待重查的入库事件已满"
    assert "重复扫描" in str(kv.get("建议"))
    await monitor.shutdown_retries()


@pytest.mark.asyncio
async def test_shutdown_cancels_waiting_retries(production_monitor: Any, emby: _FakeEmby, caplog: pytest.LogCaptureFixture) -> None:
    monitor = await production_monitor()
    caplog.set_level(logging.WARNING)

    await monitor.on_media_added(_unscraped_episode_event("e1", f"{SHOW_DIR}/S01E01.mkv"))
    assert monitor.pending_retry_count() == 1

    await asyncio.wait_for(ingest_monitor_module.shutdown_ingest_monitor(), timeout=1.0)

    assert monitor.pending_retry_count() == 0
    assert len(emby.detail_calls()) == 1
    assert _warnings(caplog, "入库监控") == []


@pytest.mark.asyncio
async def test_retry_failure_is_logged_with_advice(
    production_monitor: Any, emby: _FakeEmby, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, instant_retries: None
) -> None:
    # 重查时监控日志库读不出来：记一条带「建议：」的告警，不再往外抛。
    monitor = await production_monitor()
    new_path = f"{SHOW_DIR}/S01E01.2160p.BluRay.REMUX.HEVC.mkv"
    emby.items = [_emby_episode("e1-2160", new_path, episode=1)]
    emby.detail_sequence = [[_unscraped_episode("e1-2160", new_path)]]
    store = monitor_log_store_module._monitor_log_store

    async def _broken_list_logs(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("disk unreadable")

    monkeypatch.setattr(store, "list_logs", _broken_list_logs)
    caplog.set_level(logging.WARNING)

    await monitor.on_media_added(_unscraped_episode_event("e1-2160", new_path))
    await monitor.wait_for_retries()

    records = _warnings(caplog, "重查失败")
    assert len(records) == 1
    assert "建议：" in records[0].getMessage()
    assert getattr(records[0], "kv", {}).get("条目ID") == "e1-2160"


def test_shutdown_hook_stops_ingest_monitor_after_webhook_worker() -> None:
    from bootstrap.lifecycle_hooks import shutdown_hooks

    names = [hook.name for hook in shutdown_hooks()]

    assert names.index("worker: stop") < names.index("dedup_ingest_monitor: stop") < names.index("task_registry: shutdown")
