from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.pages.dashboard_recent_loader import load_dashboard_recent_context

pytestmark = pytest.mark.asyncio


async def test_recent_loader_treats_invalid_recent_total_as_zero() -> None:
    result = await load_dashboard_recent_context(store=None, recent_total="bad")  # type: ignore[arg-type]

    assert result["stats"]["recent_count"] == 0
    assert result["recent_items"] == []


async def test_recent_loader_can_skip_duplicate_emby_request(monkeypatch: pytest.MonkeyPatch) -> None:
    class Store:
        async def list_for_ui(self):
            return [type("Item", (), {"display_title": "缓存标题", "poster_url": "/poster.jpg", "added_at": None})()]

    async def _unexpected_emby(**_kwargs):
        raise AssertionError("home endpoint must not duplicate /recent Emby request")

    monkeypatch.setattr("services.pages.dashboard_recent_loader.load_emby_recent_items", _unexpected_emby)

    result = await load_dashboard_recent_context(
        store=Store(),
        recent_total=1,
        prefer_emby=False,
    )

    assert result["recent_items"][0].display_title == "缓存标题"


async def test_push_items_use_only_successfully_sent_notification_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Store:
        async def list_for_ui(self):
            return [SimpleNamespace(display_title="真实成功推送", added_at="2026-07-12T10:00:00Z")]

    async def _emby_recent(**_kwargs):
        return [SimpleNamespace(display_title="仅仅存在于 Emby 媒体库", added_at="2026-07-12T10:01:00Z")]

    monkeypatch.setattr("services.pages.dashboard_recent_loader.load_emby_recent_items", _emby_recent)

    result = await load_dashboard_recent_context(
        store=Store(),
        recent_total=1,
        prefer_emby=True,
    )

    assert result["recent_items"][0].display_title == "仅仅存在于 Emby 媒体库"
    assert [item.text for item in result["push_items"]] == ["入库：真实成功推送"]


async def test_push_items_do_not_pad_empty_success_history() -> None:
    class Store:
        async def list_for_ui(self):
            return []

    result = await load_dashboard_recent_context(
        store=Store(),
        recent_total=0,
        prefer_emby=False,
    )

    assert result["push_items"] == []
