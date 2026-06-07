from __future__ import annotations

from types import SimpleNamespace
from typing import Awaitable, Callable

import pytest
from fastapi import HTTPException

from services.dedup.api import pending


class _ArrayJsonRequest(SimpleNamespace):
    async def body(self) -> bytes:
        return b'["not", "an", "object"]'

    async def json(self) -> list[str]:
        return ["not", "an", "object"]


pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("handler", "args"),
    [
        (pending.batch_approve_pending, {}),
        (pending.batch_reject_pending, {}),
        (pending.approve_pending_item, {"item_id": "pending-1"}),
        (pending.reject_pending_item, {"item_id": "pending-1"}),
    ],
)
async def test_pending_mutations_reject_non_object_json_body(
    handler: Callable[..., Awaitable[object]],
    args: dict[str, str],
) -> None:
    with pytest.raises(HTTPException) as exc_info:
        await handler(_ArrayJsonRequest(), user="admin", **args)

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "JSON_OBJECT_REQUIRED"
