from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.pages.dashboard_recent_loader import load_dashboard_recent_context

pytestmark = pytest.mark.asyncio


async def test_dashboard_recent_context_uses_emby_when_recent_store_is_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _fake_emby_recent_items(*, app, cur_settings, limit: int):
        assert app is not None
        assert cur_settings is not None
        assert limit == 12
        return [
            SimpleNamespace(
                display_title="Emby 新片",
                text="Emby 新片",
                poster_url="/poster_cache/emby-new.jpg",
                media_type="movie",
                added_at="2026-06-26T10:00:00Z",
            )
        ]

    monkeypatch.setattr(
        "services.pages.dashboard_recent_loader.load_emby_recent_items",
        _fake_emby_recent_items,
        raising=False,
    )

    ctx = await load_dashboard_recent_context(
        app=SimpleNamespace(state=SimpleNamespace()),
        cur_settings=SimpleNamespace(EMBY_BASE_URL="http://emby:8096", EMBY_API_KEY="secret-token"),
        store=None,
        recent_total=0,
        limit=12,
    )

    assert ctx["recent_items"][0].display_title == "Emby 新片"
    assert ctx["poster_wall_urls"][0] == "/poster_cache/emby-new.jpg"
    assert ctx["push_items"][0].text == "入库：Emby 新片"
