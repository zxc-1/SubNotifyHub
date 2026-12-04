"""MediaHelp 订阅列表读不全时，分享链接要给用户一句明白话，不能抛错、不能重复建订阅。

分享链接流程里有四处要看订阅列表：发链接前判断「订阅过没有」（强制刷新缓存，读不全抛 MediaHelpSubscriptionListUnavailable）；
加链接、建好订阅后找 uuid、订阅在 MediaHelp 端被删后重建再加链接（#332 起都先严格读一遍完整列表，读不全抛
SubscriptionStateUnavailable，不 PUT、不重建）。异常漏出去时用户收不到回复；原因原样回给用户是一句看不懂的英文，
而且后两处订阅其实已经建好了，用户却不知道。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from forward_bridge import mh_api, sub_cache, subscription_coordination, subscription_receipts, subscriptions
from tg_bot.features.share import share_mh, share_usecase

SHARE_URL = "https://115.com/s/swabcdef123?password=ab12"
TMDB_ID = 4242
OLD_SUBSCRIPTION = {"uuid": "uuid-old", "params": {"tmdb_id": TMDB_ID, "media_type": "tv", "name": "Demo", "user_custom_links": []}}


class _FakeMediaHelp:
    """订阅列表 + 订阅更新（PUT）+ 立即执行 + 建订阅，按测试需要应答。"""

    def __init__(self) -> None:
        self.listing_ok = True
        # 建过这么多次订阅之后订阅列表开始 503；None 表示一直按 listing_ok
        self.list_fails_after_creates: int | None = None
        self.items: list[dict[str, Any]] = []
        self.put_status = 200
        self.created: list[object] = []
        self.writes: list[str] = []

    def _listing_available(self) -> bool:
        if self.list_fails_after_creates is not None and len(self.created) >= self.list_fails_after_creates:
            return False
        return self.listing_ok

    async def list_request(self, method: str, url: str, *, default: Any = None, params: dict[str, Any] | None = None, **_kw: Any):
        if not self._listing_available():
            return 503, default, "HTTP 503", "busy"
        return 200, {"code": 0, "data": {"items": [dict(item) for item in self.items], "total": len(self.items), "page_size": 20}}, None, ""

    async def share_request(self, method: str, url: str, *, default: Any = None, **_kw: Any):
        self.writes.append(f"{method} {url.rsplit('/', 1)[-1]}")
        return self.put_status, {"code": 0}, None, ""

    async def execute(self, uuid: str) -> tuple[bool, str]:
        self.writes.append(f"EXECUTE {uuid}")
        return True, "ok"

    async def create(self, payload: object) -> tuple[bool, str]:
        self.created.append(payload)
        return True, "created"


async def _fake_subscribe_payload(**kwargs: Any) -> SimpleNamespace:
    return SimpleNamespace(name=kwargs.get("name") or "Demo", year=kwargs.get("year"), type=kwargs.get("type") or "tv")


@pytest.fixture
def fake_mh(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    old_cache = dict(sub_cache.SUB_CACHE)
    fake = _FakeMediaHelp()
    settings = SimpleNamespace(MEDIAHELP_BASE="https://mediahelp.invalid", MEDIAHELP_TOKEN="t", ENABLE_SEASON_FILTER=False)

    # 订阅锁和「改到一半」的记录落到临时目录，不碰开发数据
    monkeypatch.setattr(subscription_coordination, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(subscription_receipts, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(sub_cache, "SUB_CACHE_INSTANCE_KEY", "")
    monkeypatch.setattr(sub_cache, "SUB_CACHE_TIME", 123.0)
    monkeypatch.setattr(sub_cache, "SUB_CACHE_LAST_REFRESH_ATTEMPT", -100.0)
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
    yield fake
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE.update(old_cache)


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
    # 列表确认没订阅 → 建订阅成功 → 加链接前严格读列表时 503：订阅已经建了，要告诉用户，链接没加上
    fake_mh.list_fails_after_creates = 1

    reply = await share_usecase.handle_share_link(1, TMDB_ID, SHARE_URL, season=1, media_type="tv")

    assert reply.text.startswith("⚠️ 订阅已创建")
    assert "订阅列表" in reply.text
    assert "state_unavailable" not in reply.text
    assert len(fake_mh.created) == 1
    assert fake_mh.writes == []


@pytest.mark.asyncio
async def test_existing_subscription_is_not_recreated_while_the_listing_is_unreadable(fake_mh: _FakeMediaHelp) -> None:
    # 已有订阅，加链接前严格读列表时 503：不 PUT、不按「被删了」去重建，回一句能照着做的话
    fake_mh.items = [OLD_SUBSCRIPTION]
    fake_mh.list_fails_after_creates = 1

    reply = await share_usecase.handle_share_link(1, TMDB_ID, SHARE_URL, season=1, media_type="tv")

    assert reply.text.startswith("❌ 已存在订阅但更新订阅加入链接失败")
    assert "订阅列表" in reply.text
    assert "state_unavailable" not in reply.text
    # 只有「确认订阅存在」那一次，没有重建
    assert len(fake_mh.created) == 1
    assert fake_mh.writes == []


@pytest.mark.asyncio
async def test_recreating_a_deleted_subscription_while_the_listing_turns_unreadable_says_it_was_resubmitted(fake_mh: _FakeMediaHelp) -> None:
    # 列表里还有旧订阅，PUT 却回 404（MediaHelp 端刚被删）→ 重建订阅 → 给新订阅加链接前列表 503
    fake_mh.items = [OLD_SUBSCRIPTION]
    fake_mh.put_status = 404
    fake_mh.list_fails_after_creates = 2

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
    assert detail.startswith("state_unavailable")
    assert fake_mh.writes == []


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        ("state_unavailable: strict subscription refresh failed (SubscriptionStateUnavailable)", share_usecase._STATE_UNCONFIRMED_TEXT),
        ("lock_unavailable: coordination timed out", share_usecase._STATE_UNCONFIRMED_TEXT),
        ("http_500", "http_500"),
        ("code_7", "code_7"),
        (None, ""),
    ],
)
def test_unconfirmed_state_details_are_shown_as_a_retry_hint(detail: object, expected: str) -> None:
    assert share_usecase._readable_detail(detail) == expected


def test_share_flow_reads_the_same_cache_object_that_refresh_replaces() -> None:
    # 上面的测试改 sub_cache 的状态、走 subscriptions / share 模块的引用，三者必须是同一个对象
    assert subscriptions.SUB_CACHE is sub_cache.SUB_CACHE
    assert share_mh.SUB_CACHE is sub_cache.SUB_CACHE
    assert share_usecase.SUB_CACHE is sub_cache.SUB_CACHE
    assert share_mh.refresh_sub_cache is sub_cache.refresh_sub_cache
