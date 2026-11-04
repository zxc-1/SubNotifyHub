"""MediaHelp 订阅列表读不全时，分享链接要给用户一句明白话，不能抛错、不能重复建订阅。

强制刷新订阅缓存在列表有一页没拿到时会抛 MediaHelpSubscriptionListUnavailable。分享链接流程里有三处会强制刷新：
发链接前判断「订阅过没有」、刚建好订阅后找它的 uuid、订阅在 MediaHelp 端被删后重建再找 uuid。
异常漏出去时，Webhook 模式下用户收不到任何回复，轮询模式下只收到一句「内部错误」，
而且后两处订阅其实已经建好了，用户却不知道。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from forward_bridge import mh_api, sub_cache, subscriptions
from tg_bot.features.share import share_mh, share_usecase

SHARE_URL = "https://115.com/s/swabcdef123?password=ab12"
TMDB_ID = 4242


class _FakeMediaHelp:
    """订阅列表 + 订阅更新（PUT）+ 立即执行 + 建订阅，按测试需要应答。"""

    def __init__(self, *, listing_ok: bool) -> None:
        self.listing_ok = listing_ok
        self.list_after_create_ok: bool | None = None
        self.put_status = 200
        self.created: list[object] = []
        self.writes: list[str] = []

    async def list_request(self, method: str, url: str, *, default: Any = None, params: dict[str, Any] | None = None, **_kw: Any):
        if not self.listing_ok:
            return 503, default, "HTTP 503", "busy"
        return 200, {"code": 0, "data": {"items": [], "total": 0, "page_size": 20}}, None, ""

    async def share_request(self, method: str, url: str, *, default: Any = None, **_kw: Any):
        self.writes.append(f"{method} {url.rsplit('/', 1)[-1]}")
        return self.put_status, {"code": 0}, None, ""

    async def execute(self, uuid: str) -> tuple[bool, str]:
        self.writes.append(f"EXECUTE {uuid}")
        return True, "ok"

    async def create(self, payload: object) -> tuple[bool, str]:
        self.created.append(payload)
        if self.list_after_create_ok is not None:
            self.listing_ok = self.list_after_create_ok
        return True, "created"


async def _fake_subscribe_payload(**kwargs: Any) -> SimpleNamespace:
    return SimpleNamespace(name=kwargs.get("name") or "Demo", year=kwargs.get("year"), type=kwargs.get("type") or "tv")


@pytest.fixture
def fake_mh(monkeypatch: pytest.MonkeyPatch):
    old_cache = dict(sub_cache.SUB_CACHE)
    old_time = sub_cache.SUB_CACHE_TIME
    old_attempt = sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT
    fake = _FakeMediaHelp(listing_ok=True)
    settings = SimpleNamespace(MEDIAHELP_BASE="https://mediahelp.invalid", MEDIAHELP_TOKEN="t", ENABLE_SEASON_FILTER=False)

    monkeypatch.setattr(sub_cache, "have_token", lambda: True)
    monkeypatch.setattr(sub_cache, "get_sub_cache_min_interval_sec", lambda: 0.0)
    monkeypatch.setattr(sub_cache, "get_sub_cache_ttl", lambda: 0)
    monkeypatch.setattr(mh_api, "mh_request_json", fake.list_request)
    monkeypatch.setattr(share_mh, "mh_request_json", fake.share_request)
    monkeypatch.setattr(share_mh, "mh_execute_subscription", fake.execute)
    monkeypatch.setattr(share_mh, "get_settings", lambda: settings)
    monkeypatch.setattr(share_usecase, "get_settings", lambda: settings)
    monkeypatch.setattr(share_usecase, "have_token", lambda: True)
    monkeypatch.setattr(share_usecase, "build_subscribe_payload", _fake_subscribe_payload)
    monkeypatch.setattr(share_usecase, "create_mediahelp_sub_task", fake.create)
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE_TIME = 123.0
    sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT = -100.0
    yield fake
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE.update(old_cache)
    sub_cache.SUB_CACHE_TIME = old_time
    sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT = old_attempt


@pytest.mark.asyncio
async def test_unreadable_listing_before_a_new_link_replies_without_creating_a_subscription(fake_mh: _FakeMediaHelp) -> None:
    # 缓存里没有这个 tmdb_id 时要强制刷新再判断；列表 503 不能当成「没订阅」去新建一个
    fake_mh.listing_ok = False

    reply = await share_usecase.handle_share_link(1, TMDB_ID, SHARE_URL, season=1, media_type="tv")

    assert "订阅列表" in reply.text
    assert "没有新建订阅" in reply.text
    assert fake_mh.created == []
    assert fake_mh.writes == []


@pytest.mark.asyncio
async def test_listing_lost_right_after_creating_still_says_the_subscription_was_created(fake_mh: _FakeMediaHelp) -> None:
    # 列表确认没订阅 → 建订阅成功 → 再读列表找 uuid 时 503：订阅已经建了，要告诉用户，链接没加上
    fake_mh.list_after_create_ok = False

    reply = await share_usecase.handle_share_link(1, TMDB_ID, SHARE_URL, season=1, media_type="tv")

    assert reply.text.startswith("⚠️ 订阅已创建")
    assert "订阅列表" in reply.text
    assert len(fake_mh.created) == 1
    assert fake_mh.writes == []


@pytest.mark.asyncio
async def test_recreating_a_deleted_subscription_while_the_listing_is_unreadable_says_it_was_resubmitted(fake_mh: _FakeMediaHelp) -> None:
    # 缓存里的订阅在 MediaHelp 端已被删（PUT 404）→ 重建订阅 → 找新 uuid 时列表 503
    fake_mh.listing_ok = False
    fake_mh.put_status = 404
    sub_cache.SUB_CACHE[TMDB_ID] = {"name": "Demo", "uuid": "uuid-old", "media_type": "tv", "raw": {"uuid": "uuid-old", "params": {}}}

    reply = await share_usecase.handle_share_link(1, TMDB_ID, SHARE_URL, season=1, media_type="tv")

    assert "已重新提交订阅" in reply.text
    assert "订阅列表" in reply.text
    # 一次来自「确认订阅存在」，一次来自重建；只重建一次
    assert len(fake_mh.created) == 2
    assert fake_mh.writes == ["PUT uuid-old"]


@pytest.mark.asyncio
async def test_unreadable_listing_is_not_reported_as_a_deleted_subscription(fake_mh: _FakeMediaHelp) -> None:
    # 「subscription_not_found」会让已存在订阅的分支去重建订阅；列表读不全不能冒充它
    fake_mh.listing_ok = False

    ok, detail = await share_mh._mh_update_subscription_and_add_link(TMDB_ID, SHARE_URL, season=1, media_type="tv")

    assert ok is False
    assert detail != "subscription_not_found"
    assert "订阅列表" in detail
    assert fake_mh.writes == []


def test_share_flow_reads_the_same_cache_object_that_refresh_replaces() -> None:
    # 上面的测试改 sub_cache 的状态、走 subscriptions / share 模块的引用，三者必须是同一个对象
    assert subscriptions.SUB_CACHE is sub_cache.SUB_CACHE
    assert share_mh.SUB_CACHE is sub_cache.SUB_CACHE
    assert share_usecase.SUB_CACHE is sub_cache.SUB_CACHE
    assert share_mh.refresh_sub_cache is sub_cache.refresh_sub_cache
