from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from services.pages import dashboard_watch_loader as loader


@pytest.mark.asyncio
async def test_load_emby_watching_treats_blank_base_url_as_unconfigured() -> None:
    calls: list[tuple[str, dict, float]] = []

    class HttpClient:
        async def get(self, url, params=None, timeout=None):
            calls.append((url, params or {}, timeout))
            raise AssertionError("should not call Emby when base url is blank")

    app = SimpleNamespace(state=SimpleNamespace(http_client=HttpClient()))
    settings = SimpleNamespace(EMBY_BASE_URL="   ", EMBY_API_KEY="token")

    result = await loader._load_emby_watching(app=app, cur_settings=settings)

    assert result == []
    assert calls == []


@pytest.mark.asyncio
async def test_watch_context_skips_recent_items_with_non_string_title() -> None:
    result = await loader.load_dashboard_watch_context(
        app=SimpleNamespace(state=SimpleNamespace()),
        cur_settings=SimpleNamespace(EMBY_BASE_URL="", EMBY_API_KEY=""),
        recent_context_task=asyncio.sleep(
            0,
            result={
                "recent_items": [
                    SimpleNamespace(display_title=123),
                    SimpleNamespace(display_title="有效标题"),
                ]
            },
        ),
    )

    assert result["watching_items"][0].name == "有效标题"
