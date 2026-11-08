"""入库监控接到生产流程的回归测试。

覆盖：
- Emby 新入库 webhook 进来后，入库监控在后台收到事件并产生检测日志 / Telegram 通知；
- 单例注入 scorer / notifier（分数不再恒为 0），构造失败时降级继续；
- 播放等非入库事件不进入库监控；
- 幂等：同一路径重复推送、同一对重复版本重复推送都不多记日志、不多发通知；
- 入库监控出错或变慢都不影响 webhook 的响应。

只 mock 外部边界：webhook 签名校验 / 远端 IP、通知队列 worker、Telegram 发送。
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from api import webhook as webhook_api
from ports.worker import EnqueueResult
from services.dedup.models import MonitorConfig
from services.dedup.services import ingest_library_lookup
from services.dedup.services import ingest_monitor as ingest_monitor_module
from services.dedup.services import notifier as dedup_notifier_module
from services.dedup.services.ingest_monitor import IngestMonitor
from services.dedup.services.notifier import DedupNotifier
from services.dedup.stores import config_store as config_store_module
from services.dedup.stores import monitor_log_store as monitor_log_store_module
from services.dedup.stores.config_store import ConfigStore
from services.dedup.stores.monitor_log_store import MonitorLogStore

OLD_PATH = "/media/movies/Inception (2010)/Inception.2010.720p.WEB-DL.x264.mkv"
NEW_PATH = "/media/movies/Inception (2010)/Inception.2010.2160p.BluRay.REMUX.HEVC.DTS-HD.MA.mkv"
GB = 1024**3


def _movie_event(item_id: str, path: str, *, tmdb: str = "27205", size: int = 2 * GB, event: str = "library.new") -> dict[str, Any]:
    return {
        "Event": event,
        "Item": {
            "Id": item_id,
            "Name": "盗梦空间",
            "Type": "Movie",
            "Path": path,
            "Size": size,
            "ProviderIds": {"Tmdb": tmdb, "Imdb": "tt1375666"},
        },
    }


@pytest.fixture
def telegram_sent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Telegram 外部边界：记录 DedupNotifier 真正要发出去的文本，不走网络。"""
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
    return ingest_monitor_module.get_ingest_monitor


async def _enable(monitor: IngestMonitor, strategy: str = "notify") -> None:
    await monitor.update_config(MonitorConfig(enabled=True, strategy=strategy))  # type: ignore[arg-type]


class _FakeWorker:
    """通知队列 worker 外部边界：只记录入队的 payload。"""

    def __init__(self) -> None:
        self.payloads: list[dict[str, Any]] = []

    async def enqueue(self, payload: Any) -> EnqueueResult:
        self.payloads.append(payload)
        return EnqueueResult.ok_result()


def _patch_webhook_boundaries(monkeypatch: pytest.MonkeyPatch, worker: _FakeWorker) -> None:
    ctx = SimpleNamespace(notifier_worker=worker, deduper=None, recent_webhook_times=[], webhook_outbox_shadow=None)
    monkeypatch.setattr(webhook_api, "get_remote_ip", lambda _request: "127.0.0.1")
    monkeypatch.setattr(webhook_api, "verify_emby_webhook", lambda _request: None)
    monkeypatch.setattr(webhook_api, "get_ctx", lambda _request: ctx)


class _WebhookRequest:
    def __init__(self, payload: dict[str, Any], worker: _FakeWorker) -> None:
        self._payload = payload
        self.url = SimpleNamespace(path="/emby/webhook")
        self.app = SimpleNamespace(state=SimpleNamespace(notifier_worker=worker, deduper=None))

    async def json(self) -> dict[str, Any]:
        return self._payload


async def _post_webhook(payload: dict[str, Any], worker: _FakeWorker) -> str:
    response = await webhook_api.emby_webhook(_WebhookRequest(payload, worker))  # type: ignore[arg-type]
    body = json.loads(bytes(response.body))
    return str(body["data"]["status"])


async def _drain_background_tasks(timeout: float = 2.0) -> None:
    pending = [task for task in asyncio.all_tasks() if task is not asyncio.current_task() and not task.done()]
    if pending:
        await asyncio.wait(pending, timeout=timeout)


class _HangingEmby:
    """Emby HTTP 外部边界：请求一直挂着，直到测试放行；放行后按网络失败处理。"""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.release = asyncio.Event()

    async def get(self, url: str, *, params: dict[str, Any], timeout: float) -> Any:
        self.calls.append({"url": url, "params": dict(params)})
        await self.release.wait()
        raise OSError("emby released")


async def _wait_until(predicate: Callable[[], bool], timeout: float = 2.0) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            return False
        await asyncio.sleep(0.01)
    return True


@pytest.mark.asyncio
async def test_emby_new_item_webhook_feeds_ingest_monitor_and_notifies_duplicate(
    production_monitor: Any, telegram_sent: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monitor = production_monitor()
    await _enable(monitor)
    worker = _FakeWorker()
    _patch_webhook_boundaries(monkeypatch, worker)

    assert await _post_webhook(_movie_event("emby-old", OLD_PATH), worker) == "ACCEPTED"
    await _drain_background_tasks()
    assert await _post_webhook(_movie_event("emby-new", NEW_PATH, size=60 * GB), worker) == "ACCEPTED"
    await _drain_background_tasks()

    # 普通入库通知照常入队，不受入库监控影响。
    assert len(worker.payloads) == 2
    logs = await monitor.get_logs()
    assert [(log.file_path, log.duplicate_of) for log in logs] == [(NEW_PATH, OLD_PATH)]
    assert logs[0].new_score > logs[0].existing_score > 0
    assert len(telegram_sent) == 1
    assert "检测到重复文件" in telegram_sent[0]
    assert NEW_PATH in telegram_sent[0]


@pytest.mark.asyncio
async def test_webhook_returns_while_item_lookup_is_still_waiting_on_emby(production_monitor: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    import core.http as http_module
    from settings.runtime import reload_settings

    hanging = _HangingEmby()

    async def _fake_get_http_client() -> _HangingEmby:
        return hanging

    monkeypatch.setattr(http_module, "get_http_client", _fake_get_http_client)
    monkeypatch.setenv("EMBY_BASE_URL", "http://emby.local:8096")
    monkeypatch.setenv("EMBY_API_KEY", "emby-key")
    reload_settings()
    ingest_library_lookup.reset_lookup_breaker()
    monitor = production_monitor()
    await _enable(monitor)
    worker = _FakeWorker()
    _patch_webhook_boundaries(monkeypatch, worker)

    # 事件没带路径和大小：入库监控要回查 Emby，而 Emby 一直不回。
    status = await asyncio.wait_for(_post_webhook({"Event": "library.new", "Item": {"Id": "emby-new", "Type": "Movie"}}, worker), timeout=1.0)

    assert status == "ACCEPTED"
    assert len(worker.payloads) == 1
    assert await _wait_until(lambda: len(hanging.calls) == 1)
    assert hanging.calls[0]["params"]["Ids"] == "emby-new"
    hanging.release.set()
    # 放行后按网络失败处理：Emby 可能还没入库完，排一次退避重查（后台等待，不占 webhook）；停服时取消。
    assert await _wait_until(lambda: monitor.pending_retry_count() == 1)
    await ingest_monitor_module.shutdown_ingest_monitor()
    assert monitor.pending_retry_count() == 0
    await _drain_background_tasks()


@pytest.mark.asyncio
async def test_production_monitor_scores_versions_and_sends_telegram(production_monitor: Any, telegram_sent: list[str]) -> None:
    monitor = production_monitor()
    await _enable(monitor)

    assert await monitor.on_media_added(_movie_event("emby-old", OLD_PATH)) is None
    match = await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB))

    assert match is not None
    assert match.existing_score > 0
    assert match.new_score > match.existing_score
    assert match.recommended_action == "keep_new"
    assert len(telegram_sent) == 1


@pytest.mark.asyncio
async def test_production_monitor_degrades_when_scorer_cannot_be_built(
    production_monitor: Any, telegram_sent: list[str], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from services.dedup.core import quality_scorer as quality_scorer_module

    def _broken_scorer(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("scorer config broken")

    monkeypatch.setattr(quality_scorer_module, "get_scorer", _broken_scorer)
    caplog.set_level(logging.WARNING)

    monitor = production_monitor()
    await _enable(monitor)
    await monitor.on_media_added(_movie_event("emby-old", OLD_PATH))
    match = await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB))

    # 评分器坏了只影响分数，检测与通知照常。
    assert match is not None
    assert (match.new_score, match.existing_score) == (0.0, 0.0)
    assert len(telegram_sent) == 1
    assert any("评分" in record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING)


@pytest.mark.asyncio
async def test_production_monitor_degrades_when_notifier_cannot_be_built(
    production_monitor: Any, telegram_sent: list[str], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def _broken_notifier(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("notify config unreadable")

    monkeypatch.setattr(dedup_notifier_module, "get_dedup_notifier", _broken_notifier)
    caplog.set_level(logging.WARNING)

    monitor = production_monitor()
    await _enable(monitor)
    await monitor.on_media_added(_movie_event("emby-old", OLD_PATH))
    match = await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB))

    # 通知服务构造失败：检测日志照常写入，只是不发 Telegram。
    assert match is not None
    assert match.new_score > match.existing_score > 0
    assert len(await monitor.get_logs()) == 1
    assert telegram_sent == []
    assert any("通知" in record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING)


@pytest.mark.asyncio
async def test_playback_webhooks_never_reach_ingest_monitor(production_monitor: Any, telegram_sent: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monitor = production_monitor()
    await _enable(monitor)
    worker = _FakeWorker()
    _patch_webhook_boundaries(monkeypatch, worker)

    await _post_webhook(_movie_event("emby-old", OLD_PATH, event="playback.start"), worker)
    await _post_webhook(_movie_event("emby-new", NEW_PATH, event="playback.stop"), worker)
    await _drain_background_tasks()

    assert await monitor.get_logs() == []
    assert monitor._known_files == {}
    assert telegram_sent == []


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"Event": "library.new"}, True),
        ({"Event": "Library.New"}, True),
        ({"NotificationType": "ItemAdded"}, True),
        ({"event": "itemadded"}, True),
        ({"Event": "playback.start"}, False),
        ({"Event": "playback.stop"}, False),
        ({"Event": "item.rate"}, False),
        ({"Event": "item.markplayed"}, False),
        ({"Event": "library.deleted"}, False),
        ({"Event": "ItemUpdated"}, False),
        ({"Event": "system.notificationtest"}, False),
        ({}, False),
    ],
)
def test_only_new_item_events_are_routed_to_ingest_monitor(payload: dict[str, Any], expected: bool) -> None:
    from services.dedup.services.ingest_monitor_hook import is_new_item_event

    assert is_new_item_event(payload) is expected


@pytest.mark.asyncio
async def test_same_file_pushed_twice_is_not_its_own_duplicate(telegram_sent: list[str]) -> None:
    monitor = IngestMonitor(notifier=DedupNotifier())
    await _enable(monitor)

    assert await monitor.on_media_added(_movie_event("emby-old", OLD_PATH)) is None
    assert await monitor.on_media_added(_movie_event("emby-old", OLD_PATH)) is None
    # 媒体库重扫后同一路径换了 Item Id 再推一次，也还是同一个文件。
    assert await monitor.on_media_added(_movie_event("emby-old-rescan", OLD_PATH)) is None

    assert await monitor.get_logs() == []
    assert telegram_sent == []


@pytest.mark.asyncio
async def test_redelivered_duplicate_event_logs_and_notifies_once(telegram_sent: list[str]) -> None:
    monitor = IngestMonitor(notifier=DedupNotifier())
    await _enable(monitor)

    await monitor.on_media_added(_movie_event("emby-old", OLD_PATH))
    first = await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB))
    again = await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB))

    assert first is not None
    assert again is None
    assert len(await monitor.get_logs()) == 1
    assert len(telegram_sent) == 1


@pytest.mark.asyncio
async def test_redelivered_old_event_after_keep_best_does_not_log_again() -> None:
    from services.dedup.core.quality_scorer import QualityScorer

    monitor = IngestMonitor(scorer=QualityScorer())
    await _enable(monitor, strategy="keep_best")

    await monitor.on_media_added(_movie_event("emby-old", OLD_PATH))
    assert await monitor.on_media_added(_movie_event("emby-new", NEW_PATH, size=60 * GB)) is not None
    # keep_best 把基准换成了新版本；Emby 重推旧文件的事件时，这一对已经记过了。
    assert await monitor.on_media_added(_movie_event("emby-old", OLD_PATH)) is None

    assert len(await monitor.get_logs()) == 1


class _BrokenLogStore:
    """监控日志库读不出来（磁盘/权限故障），用来验证入库监控出错不外溢。"""

    def __init__(self) -> None:
        self.list_calls = 0

    async def list_logs(self, *, limit: int = 1000) -> list[Any]:
        self.list_calls += 1
        raise OSError("monitor.db is unreadable")

    async def list_known_files(self) -> list[Any]:
        return []


@pytest.mark.asyncio
async def test_ingest_monitor_failure_does_not_break_webhook(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    store = _BrokenLogStore()
    monitor = IngestMonitor(log_store=store)
    await _enable(monitor)
    monkeypatch.setattr(ingest_monitor_module, "_ingest_monitor", monitor)
    worker = _FakeWorker()
    _patch_webhook_boundaries(monkeypatch, worker)
    caplog.set_level(logging.WARNING)

    assert await _post_webhook(_movie_event("emby-old", OLD_PATH), worker) == "ACCEPTED"
    await _drain_background_tasks()

    assert len(worker.payloads) == 1
    assert store.list_calls == 1
    assert any("入库监控" in record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING)


class _SlowLogStore:
    """监控日志库很慢：首次读取会一直等到测试放行。"""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.finished = False

    async def list_logs(self, *, limit: int = 1000) -> list[Any]:
        self.started.set()
        await self.release.wait()
        return []

    async def list_known_files(self) -> list[Any]:
        return []

    async def set_known_file(self, file: Any) -> None:
        self.finished = True

    async def add_log(self, log: Any) -> None:
        self.finished = True


@pytest.mark.asyncio
async def test_webhook_returns_before_ingest_monitor_finishes(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _SlowLogStore()
    monitor = IngestMonitor(log_store=store)
    await _enable(monitor)
    monkeypatch.setattr(ingest_monitor_module, "_ingest_monitor", monitor)
    worker = _FakeWorker()
    _patch_webhook_boundaries(monkeypatch, worker)

    assert await asyncio.wait_for(_post_webhook(_movie_event("emby-old", OLD_PATH), worker), timeout=1.0) == "ACCEPTED"
    await asyncio.wait_for(store.started.wait(), timeout=1.0)
    assert store.finished is False

    store.release.set()
    await _drain_background_tasks()
    assert store.finished is True


@pytest.mark.asyncio
async def test_schedule_drops_events_when_backlog_is_full(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.dedup.services import ingest_monitor_hook

    store = _SlowLogStore()
    monitor = IngestMonitor(log_store=store)
    await _enable(monitor)
    monkeypatch.setattr(ingest_monitor_module, "_ingest_monitor", monitor)
    monkeypatch.setattr(ingest_monitor_hook, "MAX_PENDING_EVENTS", 1)

    first = ingest_monitor_hook.schedule_ingest_monitor(_movie_event("emby-old", OLD_PATH))
    second = ingest_monitor_hook.schedule_ingest_monitor(_movie_event("emby-new", NEW_PATH))
    not_new = ingest_monitor_hook.schedule_ingest_monitor(_movie_event("emby-x", NEW_PATH, event="playback.start"))

    assert first is not None
    assert second is None
    assert not_new is None
    store.release.set()
    await asyncio.wait_for(first, timeout=1.0)
