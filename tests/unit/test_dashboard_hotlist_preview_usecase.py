from __future__ import annotations

import asyncio
from types import SimpleNamespace

from services.dashboard.usecases import get_dashboard_usecase


def _logger():
    return SimpleNamespace(
        detail=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
    )


def test_hotlist_preview_total_count_uses_full_group_count(monkeypatch) -> None:
    from douban_hotlist import store as hotlist_store

    monkeypatch.setattr(
        hotlist_store,
        "list_subscriptions",
        lambda: [
            {"list_key": "movie", "list_name": "电影"},
            {"list_key": "tv", "list_name": "剧集"},
            {"list_key": "anime", "list_name": "动漫"},
            {"list_key": "variety", "list_name": "综艺"},
        ],
    )
    uc = get_dashboard_usecase(logger=_logger())

    result = asyncio.run(uc.get_hotlist_preview(trace_id="hotlist-preview"))

    assert len(result["payload"]["subscriptions"]) == 3
    assert result["payload"]["total_count"] == 4
