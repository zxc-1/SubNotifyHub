from __future__ import annotations

import pytest
from fastapi import HTTPException

import services.hotlist.usecases as usecases_module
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
    baselines: list[dict] = []

    def _upsert_subscription(**kwargs):
        calls.append(kwargs)
        return True

    monkeypatch.setattr(hotlist_store, "get_subscription", lambda **_kwargs: None)
    monkeypatch.setattr(hotlist_store, "create_subscription", _upsert_subscription)
    # 基线是后台任务（外部副作用），这里只确认排上了
    monkeypatch.setattr(usecases_module, "_schedule_baseline", lambda **kwargs: baselines.append(kwargs))

    result = await HotlistUsecase().add_subscription(
        chat_id=42,
        list_url="https://m.douban.com/subject_collection/movie_real_time_hotest/",
        mode="incremental",
    )

    assert result == {"already_subscribed": False, "list_key": "movie_real_time_hotest"}
    assert calls == [
        {
            "chat_id": 42,
            "list_key": "movie_real_time_hotest",
            "list_url": "https://m.douban.com/subject_collection/movie_real_time_hotest/",
            "mode": "incremental",
            # 新订阅写入首轮状态（只追新、先做基线），与 TG 新订阅一致
            "filters": {},
            "system_filters": {
                "sub_policy": "new_only",
                "page_size": 20,
                "baseline_pages": 1,
                "backfill_cursor": 0,
                "baseline_ready": False,
                "baseline_attempts": 0,
            },
        }
    ]
    assert baselines == [{"chat_id": 42, "list_key": "movie_real_time_hotest"}]
