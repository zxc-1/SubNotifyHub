from __future__ import annotations

import pytest

from services.pages.dashboard_recent_loader import load_dashboard_recent_context

pytestmark = pytest.mark.asyncio


async def test_recent_loader_treats_invalid_recent_total_as_zero() -> None:
    result = await load_dashboard_recent_context(store=None, recent_total="bad")  # type: ignore[arg-type]

    assert result["stats"]["recent_count"] == 0
    assert result["recent_items"] == []
