"""入库监控查 Emby 的熔断：Emby 停机 / 连不上时不让每条入库事件都等满超时。

只 mock 外部边界：Emby HTTP（夹具复用基线测试模块）；时钟用 monkeypatch 推进。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx
import pytest

from services.dedup.services import ingest_event_retry
from services.dedup.services import ingest_library_lookup as lookup
from tests.unit import test_dedup_ingest_monitor_library_baseline as _baseline
from tests.unit.test_dedup_ingest_monitor_library_baseline import SHOW_DIR, _FakeEmby, _unscraped_episode_event, _warnings

emby = _baseline.emby
production_monitor = _baseline.production_monitor
_fresh_warn_throttle = _baseline._fresh_warn_throttle


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr(lookup, "_monotonic", lambda: fake.now)
    return fake


@pytest.mark.asyncio
async def test_repeated_connection_failures_pause_emby_queries(emby: _FakeEmby, clock: _Clock, caplog: pytest.LogCaptureFixture) -> None:
    emby.error = httpx.ConnectError("connection refused")
    caplog.set_level(logging.WARNING)

    causes = [(await lookup.fetch_emby_item(f"item-{index}"))[1] for index in range(6)]

    assert len(emby.calls) == lookup.BREAKER_THRESHOLD
    assert causes[: lookup.BREAKER_THRESHOLD] == ["ConnectError"] * lookup.BREAKER_THRESHOLD
    assert causes[lookup.BREAKER_THRESHOLD :] == [lookup.BREAKER_OPEN] * (6 - lookup.BREAKER_THRESHOLD)
    records = _warnings(caplog, "暂停查询")
    assert len(records) == 1
    assert "建议：" in records[0].getMessage()


@pytest.mark.asyncio
async def test_queries_resume_after_cooldown_and_success_closes_the_breaker(emby: _FakeEmby, clock: _Clock) -> None:
    emby.error = httpx.ConnectError("connection refused")
    for index in range(lookup.BREAKER_THRESHOLD):
        await lookup.fetch_emby_item(f"item-{index}")
    emby.error = None
    emby.items = [{"Id": "back", "Type": "Movie", "Path": "/m/back.mkv"}]

    clock.now += lookup.BREAKER_COOLDOWN_SECONDS - 1
    assert (await lookup.fetch_emby_item("back"))[1] == lookup.BREAKER_OPEN
    clock.now += 1
    item, cause = await lookup.fetch_emby_item("back")

    assert cause is None and item is not None
    # 恢复后连续失败要重新数满阈值才再暂停
    emby.error = httpx.ConnectError("flap")
    calls_before = len(emby.calls)
    for index in range(lookup.BREAKER_THRESHOLD - 1):
        await lookup.fetch_emby_item(f"flap-{index}")
    assert len(emby.calls) - calls_before == lookup.BREAKER_THRESHOLD - 1


@pytest.mark.asyncio
async def test_failed_probe_after_cooldown_pauses_again_without_more_requests(emby: _FakeEmby, clock: _Clock) -> None:
    emby.error = httpx.ConnectError("connection refused")
    for index in range(lookup.BREAKER_THRESHOLD):
        await lookup.fetch_emby_item(f"item-{index}")

    clock.now += lookup.BREAKER_COOLDOWN_SECONDS
    await lookup.fetch_emby_item("probe")
    await lookup.fetch_emby_item("after-probe")

    assert len(emby.calls) == lookup.BREAKER_THRESHOLD + 1


@pytest.mark.asyncio
async def test_timeouts_and_server_errors_count_but_client_errors_do_not(emby: _FakeEmby, clock: _Clock, monkeypatch: pytest.MonkeyPatch) -> None:
    # 401 / 404 是配置或条目的问题，Emby 本身是好的，响应也很快：不暂停。
    emby.detail_status = 401
    for index in range(lookup.BREAKER_THRESHOLD + 2):
        await lookup.fetch_emby_item(f"auth-{index}")
    assert len(emby.calls) == lookup.BREAKER_THRESHOLD + 2

    emby.calls.clear()
    emby.detail_status = 503
    for index in range(lookup.BREAKER_THRESHOLD + 2):
        await lookup.fetch_emby_item(f"down-{index}")
    assert len(emby.calls) == lookup.BREAKER_THRESHOLD

    lookup.reset_lookup_breaker()
    emby.calls.clear()
    emby.detail_status = 200
    emby.hang = True
    monkeypatch.setattr(lookup, "LOOKUP_TIMEOUT_SECONDS", 0.01)
    for index in range(lookup.BREAKER_THRESHOLD + 2):
        await lookup.fetch_emby_item(f"slow-{index}")
    assert len(emby.calls) == lookup.BREAKER_THRESHOLD


@pytest.mark.asyncio
async def test_unscraped_events_wait_for_retry_while_emby_is_down(
    production_monitor: Any, emby: _FakeEmby, clock: _Clock, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Emby 停机时整季导入：前几条连不上，之后的不再请求 Emby，全都排进退避重查，而不是直接跳过。
    gate = asyncio.Event()

    async def _held(_seconds: float) -> None:
        await gate.wait()

    monkeypatch.setattr(ingest_event_retry, "_backoff", _held)
    monitor = await production_monitor()
    emby.error = httpx.ConnectError("connection refused")
    caplog.set_level(logging.WARNING)

    for episode in range(1, 9):
        await monitor.on_media_added(_unscraped_episode_event(f"e{episode}", f"{SHOW_DIR}/S01E{episode:02d}.mkv"))

    assert len(emby.calls) == lookup.BREAKER_THRESHOLD
    assert monitor.pending_retry_count() == 8
    assert _warnings(caplog, "入库监控跳过") == []
    await monitor.shutdown_retries()


async def _open_breaker(emby: _FakeEmby) -> None:
    emby.error = httpx.ConnectError("connection refused")
    for index in range(lookup.BREAKER_THRESHOLD):
        await lookup.fetch_emby_item(f"item-{index}")


@pytest.mark.asyncio
async def test_only_one_probe_goes_out_while_emby_may_still_be_down(emby: _FakeEmby, clock: _Clock) -> None:
    # 冷却到点时整季事件同时在等：只放一个请求去试，其余不跟着一起等超时。
    await _open_breaker(emby)
    emby.error = None
    emby.delay = 0.05
    clock.now += lookup.BREAKER_COOLDOWN_SECONDS

    causes = [cause for _item, cause in await asyncio.gather(*(lookup.fetch_emby_item(f"burst-{index}") for index in range(5)))]

    assert len(emby.calls) == lookup.BREAKER_THRESHOLD + 1
    assert causes.count(lookup.BREAKER_OPEN) == 4
    # 试探成功后恢复正常：同时来的请求都放行
    calls_before = len(emby.calls)
    await asyncio.gather(*(lookup.fetch_emby_item(f"after-{index}") for index in range(5)))
    assert len(emby.calls) - calls_before == 5


@pytest.mark.asyncio
async def test_every_cooldown_gets_a_new_probe_while_emby_stays_down(emby: _FakeEmby, clock: _Clock) -> None:
    await _open_breaker(emby)
    for _round in range(3):
        clock.now += lookup.BREAKER_COOLDOWN_SECONDS
        await lookup.fetch_emby_item("probe")

    assert len(emby.calls) == lookup.BREAKER_THRESHOLD + 3


@pytest.mark.asyncio
async def test_failed_probes_do_not_repeat_the_outage_warning(emby: _FakeEmby, clock: _Clock, caplog: pytest.LogCaptureFixture) -> None:
    from core.logging import _throttle_map

    caplog.set_level(logging.WARNING)
    await _open_breaker(emby)
    _throttle_map.clear()  # 冷却 60 秒长于告警节流的 30 秒：不能靠节流去重
    clock.now += lookup.BREAKER_COOLDOWN_SECONDS
    await lookup.fetch_emby_item("probe")

    assert len(_warnings(caplog, "暂停查询")) == 1


@pytest.mark.asyncio
async def test_cancelled_probe_lets_the_next_request_probe(emby: _FakeEmby, clock: _Clock) -> None:
    # 试探请求被取消（单条事件总时长上限 / 停服）：不能一直占着试探名额，让熔断再也关不上。
    await _open_breaker(emby)
    emby.error = None
    emby.hang = True
    clock.now += lookup.BREAKER_COOLDOWN_SECONDS
    probe = asyncio.ensure_future(lookup.fetch_emby_item("probe"))
    await asyncio.sleep(0)
    probe.cancel()
    await asyncio.gather(probe, return_exceptions=True)
    emby.hang = False
    emby.items = [{"Id": "next", "Type": "Movie", "Path": "/m/next.mkv"}]

    item, cause = await lookup.fetch_emby_item("next")

    assert cause is None and item is not None


@pytest.mark.asyncio
async def test_changing_the_emby_address_starts_counting_again(emby: _FakeEmby, clock: _Clock, monkeypatch: pytest.MonkeyPatch) -> None:
    from settings.runtime import reload_settings

    await _open_breaker(emby)
    emby.error = None
    emby.items = [{"Id": "moved", "Type": "Movie", "Path": "/m/moved.mkv"}]
    monkeypatch.setenv("EMBY_BASE_URL", "http://emby-new.local:8096")
    reload_settings()

    item, cause = await lookup.fetch_emby_item("moved")

    assert cause is None and item is not None


@pytest.mark.asyncio
async def test_baseline_lookups_while_paused_do_not_warn_per_event(emby: _FakeEmby, clock: _Clock, caplog: pytest.LogCaptureFixture) -> None:
    from services.dedup.models import MediaFile
    from services.dedup.services.ingest_event_identity import EventIdentity

    await _open_breaker(emby)
    caplog.set_level(logging.WARNING)
    calls_before = len(emby.calls)

    found = await lookup.lookup_emby_versions(
        EventIdentity(kind="movie", media_key="27205", tmdb_id="27205"), MediaFile(file_id="n", path="/m/n.mkv", name="n", size=1)
    )

    assert found is None
    assert len(emby.calls) == calls_before
    assert _warnings(caplog, "查询 Emby 现有版本失败") == []
