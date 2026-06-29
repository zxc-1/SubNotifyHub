from __future__ import annotations

import pytest
from fastapi import HTTPException

from douban_hotlist import store as hotlist_store
from services.hotlist.usecases import HotlistUsecase


@pytest.mark.asyncio
async def test_hotlist_usecase_rejects_blank_list_url() -> None:
    with pytest.raises(HTTPException) as exc:
        await HotlistUsecase().add_subscription(chat_id=1, list_url="   ")
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_hotlist_usecase_rejects_blank_list_key_on_delete() -> None:
    with pytest.raises(HTTPException) as exc:
        await HotlistUsecase().delete_subscription(chat_id=1, list_key="\t")
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_hotlist_usecase_normalizes_subject_collection_url_before_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []

    def _upsert_subscription(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(hotlist_store, "upsert_subscription", _upsert_subscription)

    result = await HotlistUsecase().add_subscription(
        chat_id=42,
        list_url="https://m.douban.com/subject_collection/movie_real_time_hotest/",
        mode="incremental",
    )

    assert result == {"ok": True}
    assert calls == [
        {
            "chat_id": 42,
            "list_key": "movie_real_time_hotest",
            "list_url": "https://m.douban.com/subject_collection/movie_real_time_hotest/",
            "mode": "incremental",
            "filters": None,
        }
    ]
