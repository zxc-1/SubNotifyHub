from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.pages.usecases import PagesUsecase

pytestmark = pytest.mark.asyncio


async def test_recent_json_uses_recent_store_api_payload_when_available() -> None:
    class Store:
        async def to_api_payload(self):
            return {"ok": True, "count": 1, "total": 1, "items": [{"display_title": "片源 A"}]}

        async def snapshot(self):
            raise AssertionError("snapshot fallback should not run when to_api_payload exists")

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(recent_store=Store())), state=SimpleNamespace(trace_id="trace-1"))

    result = await PagesUsecase().get_recent_json(request=request, limit=10)

    assert result == {"ok": True, "count": 1, "total": 1, "items": [{"display_title": "片源 A"}]}


async def test_recent_json_api_payload_still_honors_limit() -> None:
    class Store:
        async def to_api_payload(self):
            return {
                "ok": True,
                "count": 3,
                "total": 3,
                "items": [
                    {"display_title": "片源 A"},
                    {"display_title": "片源 B"},
                    {"display_title": "片源 C"},
                ],
            }

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(recent_store=Store())), state=SimpleNamespace(trace_id="trace-1"))

    result = await PagesUsecase().get_recent_json(request=request, limit=2)

    assert result["items"] == [{"display_title": "片源 A"}, {"display_title": "片源 B"}]
    assert result["count"] == 2
    assert result["total"] == 3
