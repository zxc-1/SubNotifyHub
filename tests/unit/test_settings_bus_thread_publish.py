from __future__ import annotations

import asyncio

from settings.runtime_reload import SettingsBus


def test_wait_for_update_wakes_when_publish_runs_in_worker_thread() -> None:
    async def scenario() -> int:
        bus = SettingsBus()
        waiter = asyncio.create_task(bus.wait_for_update(bus.version(), timeout=0.5))
        await asyncio.sleep(0)

        await asyncio.to_thread(bus.publish)

        return await waiter

    assert asyncio.run(scenario()) == 1


def test_publish_does_not_raise_when_waiter_loop_is_closed() -> None:
    bus = SettingsBus()
    loop = asyncio.new_event_loop()

    async def prepare_waiter_event() -> None:
        bus._ensure_event()

    loop.run_until_complete(prepare_waiter_event())
    loop.close()

    assert bus.publish() == 1
