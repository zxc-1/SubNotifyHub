"""订阅列表没读全时，订阅缓存不能被清空或截断。

以前任一页失败（5xx、非 200、200 但不是 JSON）都当成「列表到此为止」：第一页失败返回 []，
后面某页失败返回前几页。强制刷新会拿它整体替换缓存，所有订阅（或后几页的订阅）都显示「未订阅」，
分享链接随后按「不存在」去重新创建订阅，Forward 的订阅任务也会在旧缓存上清掉 pending。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from forward_bridge import errors, mh_api, sub_cache


def _page(start: int, count: int, *, total: int) -> dict[str, Any]:
    items = [{"uuid": f"uuid-{n}", "params": {"tmdb_id": 1000 + n, "name": f"Show {n}"}} for n in range(start, start + count)]
    return {"code": 0, "data": {"items": items, "total": total, "page_size": 20}}


FIRST_PAGE_5XX = {1: (503, {"message": "busy"})}
LATER_PAGE_5XX = {1: (200, _page(0, 20, total=25)), 2: (503, {"message": "busy"})}
FAILED_LISTINGS = [
    pytest.param(FIRST_PAGE_5XX, id="first-page-5xx"),
    pytest.param(LATER_PAGE_5XX, id="later-page-5xx"),
]
CACHES = [
    pytest.param({}, id="empty-cache"),
    pytest.param({("tv", 1001): {"name": "Show 1", "uuid": "uuid-1"}, ("tv", 7777): {"name": "Show on page 2", "uuid": "uuid-7777"}}, id="warm-cache"),
]


def _fake_pages(monkeypatch: pytest.MonkeyPatch, answers: dict[int, tuple[int, Any]]) -> list[int]:
    """answers: page -> (status_code, json_body)；json_body 为 None 表示响应不是 JSON。"""
    requested: list[int] = []

    async def fake_request_json(method: str, url: str, *, default: Any = None, params: dict[str, Any] | None = None, **_kw: Any):
        page = int((params or {})["page"])
        requested.append(page)
        status, body = answers[page]
        data = default if body is None else body
        return status, data, (f"HTTP {status}" if status >= 400 else None), ""

    monkeypatch.setattr(mh_api, "mh_request_json", fake_request_json)
    return requested


@pytest.mark.asyncio
async def test_listing_reads_every_page_when_all_pages_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    requested = _fake_pages(monkeypatch, {1: (200, _page(0, 20, total=25)), 2: (200, _page(20, 5, total=25))})

    items = await mh_api.mh_list_subscriptions()

    assert requested == [1, 2]
    assert [item["uuid"] for item in items or []] == [f"uuid-{n}" for n in range(25)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answers",
    [
        *FAILED_LISTINGS,
        pytest.param({1: (200, None)}, id="first-page-not-json"),
        pytest.param({1: (200, _page(0, 20, total=25)), 2: (200, None)}, id="later-page-not-json"),
        pytest.param({1: (200, {"code": 401, "message": "token expired", "data": None})}, id="business-error-code"),
    ],
)
async def test_listing_reports_none_when_any_page_fails(monkeypatch: pytest.MonkeyPatch, answers: dict[int, tuple[int, Any]]) -> None:
    _fake_pages(monkeypatch, answers)

    assert await mh_api.mh_list_subscriptions() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [0, 200, None])
async def test_listing_with_a_success_code_and_no_data_is_an_empty_account(monkeypatch: pytest.MonkeyPatch, code: int | None) -> None:
    # 和创建 / 更新 / 执行订阅一样：code 为 None / 0 / 200 算成功；新账号还没有订阅时不能被当成失败
    _fake_pages(monkeypatch, {1: (200, {"code": code, "data": None})})

    assert await mh_api.mh_list_subscriptions() == []


@pytest.fixture
def cache_state(monkeypatch: pytest.MonkeyPatch):
    old_cache = dict(sub_cache.SUB_CACHE)
    old_time = sub_cache.SUB_CACHE_TIME
    old_attempt = sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT
    monkeypatch.setattr(sub_cache, "SUB_CACHE_INSTANCE_KEY", "")
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)
    monkeypatch.setattr(sub_cache, "get_sub_cache_min_interval_sec", lambda: 0.0)
    monkeypatch.setattr(sub_cache, "get_sub_cache_ttl", lambda: 0)
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE_TIME = 123.0
    sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT = -100.0
    yield
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE.update(old_cache)
    sub_cache.SUB_CACHE_TIME = old_time
    sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT = old_attempt


@pytest.mark.asyncio
@pytest.mark.parametrize("cached", CACHES)
@pytest.mark.parametrize("answers", FAILED_LISTINGS)
async def test_forced_refresh_raises_and_keeps_the_cache_when_the_listing_is_incomplete(
    monkeypatch: pytest.MonkeyPatch, cache_state: None, cached: dict[tuple[str, int], dict[str, Any]], answers: dict[int, tuple[int, Any]]
) -> None:
    sub_cache.SUB_CACHE.update(cached)
    _fake_pages(monkeypatch, answers)

    with pytest.raises(errors.MediaHelpSubscriptionListUnavailable):
        await sub_cache.refresh_sub_cache(force=True)

    assert sub_cache.SUB_CACHE == cached
    assert sub_cache.SUB_CACHE_TIME == 123.0


def test_incomplete_listing_error_is_a_runtime_error_for_existing_handlers() -> None:
    # 登录后刷新、订阅列表 / 状态查询按 RuntimeError 降级为当前缓存；Forward 订阅任务按 Exception 保留 pending
    assert issubclass(errors.MediaHelpSubscriptionListUnavailable, errors.MediaHelpError)
    assert issubclass(errors.MediaHelpSubscriptionListUnavailable, RuntimeError)


@pytest.mark.asyncio
@pytest.mark.parametrize("cached", CACHES)
@pytest.mark.parametrize("answers", FAILED_LISTINGS)
async def test_background_refresh_keeps_the_cache_without_raising_when_the_listing_is_incomplete(
    monkeypatch: pytest.MonkeyPatch, cache_state: None, cached: dict[tuple[str, int], dict[str, Any]], answers: dict[int, tuple[int, Any]]
) -> None:
    sub_cache.SUB_CACHE.update(cached)
    _fake_pages(monkeypatch, answers)

    await sub_cache.refresh_sub_cache(force=False)

    assert sub_cache.SUB_CACHE == cached
    assert sub_cache.SUB_CACHE_TIME == 123.0


@pytest.mark.asyncio
async def test_complete_listing_still_replaces_the_cache(monkeypatch: pytest.MonkeyPatch, cache_state: None) -> None:
    sub_cache.SUB_CACHE.update({("tv", 9999): {"name": "deleted upstream", "uuid": "uuid-gone"}})
    _fake_pages(monkeypatch, {1: (200, _page(0, 3, total=3))})

    await sub_cache.refresh_sub_cache(force=True)

    # 键是 (media_type, tmdb_id)；这几页的订阅没写类型
    assert sorted(sub_cache.SUB_CACHE) == [("", 1000), ("", 1001), ("", 1002)]
    assert sub_cache.SUB_CACHE_TIME != 123.0


@pytest.mark.asyncio
async def test_forward_subscribe_job_keeps_pending_when_the_listing_after_subscribing_fails(monkeypatch: pytest.MonkeyPatch, cache_state: None) -> None:
    # 订阅已建好，但刷新缓存时订阅列表 503：清掉 pending 后 Forward 会在旧缓存上看到「未订阅」
    from forward_bridge import jobs
    from forward_bridge.models import ForwardSubscribePayload

    events: list[str] = []
    _fake_pages(monkeypatch, LATER_PAGE_5XX)

    class _State:
        async def clear_pending(self, key: object) -> None:
            events.append(f"clear:{key}")

    async def ensure_mediahelp_subscription_from_payload(_payload: ForwardSubscribePayload) -> tuple[bool, str]:
        return True, "ok"

    routes_module = SimpleNamespace(
        _pending_key=lambda tmdb_id, season, media_type="": (int(tmdb_id), season, media_type),
        ensure_mediahelp_subscription_from_payload=ensure_mediahelp_subscription_from_payload,
        refresh_sub_cache=sub_cache.refresh_sub_cache,
        _STATE=_State(),
        notify_mediahelp=lambda *_args, **_kwargs: None,
        biz=SimpleNamespace(
            warn_once=lambda *_args, **_kwargs: events.append("warn_refresh"),
            fail=lambda *_args, **_kwargs: events.append("fail"),
        ),
    )
    monkeypatch.setattr(jobs, "_routes_module", lambda: routes_module)

    await jobs.ensure_sub_job(ForwardSubscribePayload(tmdbid="1396", name="Breaking Bad", type="tv", season=2), 1396, 2)

    assert events == ["warn_refresh"]


@pytest.mark.asyncio
@pytest.mark.parametrize("force", [False, True])
async def test_incomplete_listing_drops_a_cache_left_from_the_previous_mediahelp_instance(
    monkeypatch: pytest.MonkeyPatch, cache_state: None, force: bool
) -> None:
    # 换了 MediaHelp 实例后第一次读列表就没读全：旧实例的订阅不能留着给订阅菜单这类直接读缓存的地方显示
    monkeypatch.setattr(sub_cache, "SUB_CACHE_INSTANCE_KEY", "previous-mediahelp-instance")
    sub_cache.SUB_CACHE.update({("tv", 1001): {"name": "Show on the old instance", "uuid": "uuid-old-instance"}})
    _fake_pages(monkeypatch, FIRST_PAGE_5XX)

    if force:
        with pytest.raises(errors.MediaHelpSubscriptionListUnavailable):
            await sub_cache.refresh_sub_cache(force=True)
    else:
        await sub_cache.refresh_sub_cache(force=False)

    assert sub_cache.SUB_CACHE == {}
    assert sub_cache.get_subscriptions_snapshot() == {}
    assert sub_cache.SUB_CACHE_TIME == 123.0
