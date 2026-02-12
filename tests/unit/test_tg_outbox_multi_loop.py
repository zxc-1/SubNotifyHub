from __future__ import annotations

import asyncio


def test_tg_outbox_can_be_used_across_multiple_event_loops() -> None:
    """Regression: OUTBOX should not crash when used under multiple loops.

    Pytest/uvicorn reloads/tests can create multiple event loops within the same
    process. If OUTBOX keeps a single global asyncio.Lock/Queue/Task state, the
    second loop will often fail with '... bound to a different event loop'.
    """

    async def _once() -> None:
        from tg_bot.infra.outbox import OUTBOX

        async def fn():
            return {"ok": True}

        res = await OUTBOX.submit(123, fn, label="test")
        assert res.get("ok") is True

    asyncio.run(_once())
    asyncio.run(_once())
