from __future__ import annotations

from types import SimpleNamespace
from typing import Awaitable, Callable

import pytest
from fastapi import HTTPException

from services.dedup.api import schedule


class _ArrayJsonRequest(SimpleNamespace):
    async def json(self) -> list[str]:
        return ["not", "an", "object"]


pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    "handler",
    [
        schedule.update_schedule_config,
        schedule.trigger_scheduled_task,
    ],
)
async def test_schedule_mutations_reject_non_object_json_body(
    handler: Callable[..., Awaitable[object]],
) -> None:
    with pytest.raises(HTTPException) as exc_info:
        await handler(_ArrayJsonRequest(), user="admin")

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "JSON_OBJECT_REQUIRED"
