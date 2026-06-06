from __future__ import annotations

import pytest

from tg_bot.common.callback_guard import CallbackGuard

pytestmark = pytest.mark.asyncio


async def test_duplicate_guard_yields_false_after_releasing_global_mutex() -> None:
    guard = CallbackGuard()

    async with guard.guard("same-key") as first_ok:
        assert first_ok is True
        async with guard.guard("same-key") as duplicate_ok:
            state = guard._state()
            assert duplicate_ok is False
            assert not state["mu"].locked()
