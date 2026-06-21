from __future__ import annotations

import pytest
from fastapi import HTTPException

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
