from __future__ import annotations

import pytest

from services.dashboard.usecases import DashboardUsecase

pytestmark = pytest.mark.asyncio


async def test_dashboard_hotlist_preview_normalizes_url_key_and_uses_builtin_title(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import douban_hotlist.store as hotlist_store

    monkeypatch.setattr(
        hotlist_store,
        "list_subscriptions",
        lambda: [
            {
                "chat_id": 100,
                "list_key": "https://m.douban.com/subject_collection/movie_real_time_hotest/",
                "list_url": "https://m.douban.com/subject_collection/movie_real_time_hotest/",
            }
        ],
    )

    uc = DashboardUsecase(logger=object())

    result = await uc.get_hotlist_preview(trace_id="trace-hotlist")

    assert result["payload"] == {
        "subscriptions": [{"list_key": "movie_real_time_hotest", "list_name": "实时热门电影", "item_count": 1}],
        "total_count": 1,
    }
