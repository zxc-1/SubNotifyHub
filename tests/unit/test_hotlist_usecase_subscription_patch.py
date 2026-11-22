from __future__ import annotations

import asyncio
from typing import Any

from douban_hotlist import store as hotlist_store
from services.hotlist.usecases import HotlistUsecase


def test_hotlist_usecase_patch_subscription_delegates_to_store_filter_patch(monkeypatch):
    calls: list[dict[str, Any]] = []

    def _patch_subscription_filters(**kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(hotlist_store, "patch_subscription_filters", _patch_subscription_filters)

    result = asyncio.run(
        HotlistUsecase().patch_subscription(
            chat_id=1001,
            list_key="movie_top250",
            patch={"kw_black": ["综艺"], "year_min": 2020},
        )
    )

    assert result == {"ok": True, "backfill_reset": False}, "没有从暂停恢复，不回退补抓游标"
    assert calls == [
        {
            "chat_id": 1001,
            "list_key": "movie_top250",
            "patch": {"kw_black": ["综艺"], "year_min": 2020},
        }
    ]
