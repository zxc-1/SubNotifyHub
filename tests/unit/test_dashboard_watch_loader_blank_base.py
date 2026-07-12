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
                    SimpleNamespace(display_title="有效标题", episode_label="S01E06"),
                ]
            },
        ),
    )

    assert result["watching_items"][0].name == "有效标题"
    assert result["watching_items"][0].ep_label == "S01E06"


@pytest.mark.asyncio
async def test_dashboard_watch_loader_emby_failure_logs_without_traceback(monkeypatch) -> None:
    calls = []

    class _Response:
        status_code = 200

        def json(self):
            return [{"Id": "u1"}]

    class _Http:
        async def get(self, url, *, params=None, timeout=None):
            del params, timeout
            if url.endswith("/Users"):
                return _Response()
            raise RuntimeError("emby disconnected")

    def _best_effort_log(*args, **kwargs):
        calls.append((args, kwargs))

    async def _recent_task():
        return {"recent_items": []}

    monkeypatch.setattr(loader, "best_effort_log", _best_effort_log)

    app = SimpleNamespace(state=SimpleNamespace(ctx=SimpleNamespace(http_client=_Http())))
    settings = SimpleNamespace(EMBY_BASE_URL="http://emby:8096", EMBY_API_KEY="key")

    result = await loader.load_dashboard_watch_context(
        app=app,
        cur_settings=settings,
        recent_context_task=_recent_task(),
    )

    assert result["watching_items"][0].name == "--"
    assert calls
    assert calls[-1][1].get("exc_info") is False
