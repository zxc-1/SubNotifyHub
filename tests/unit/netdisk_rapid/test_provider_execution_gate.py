from __future__ import annotations

import asyncio
import importlib

import pytest

pytestmark = pytest.mark.asyncio


def provider_execution_gate_type():
    try:
        module = importlib.import_module("services.netdisk_rapid.provider_execution_gate")
    except ModuleNotFoundError:
        pytest.fail("provider execution gate is not implemented")
    return module.ProviderExecutionGate


async def test_configured_capacity_one_serializes_provider_execution() -> None:
    gate = provider_execution_gate_type()({"guangya_share": 1})
    first_entered = asyncio.Event()
    release_first = asyncio.Event()
    second_entered = asyncio.Event()

    async def first() -> None:
        async with gate.hold("guangya_share"):
            first_entered.set()
            await release_first.wait()

    async def second() -> None:
        await first_entered.wait()
        async with gate.hold("guangya_share"):
            second_entered.set()

    first_task = asyncio.create_task(first())
    second_task = asyncio.create_task(second())
    await asyncio.wait_for(first_entered.wait(), timeout=1)
    await asyncio.sleep(0)

    assert second_entered.is_set() is False

    release_first.set()
    await asyncio.wait_for(asyncio.gather(first_task, second_task), timeout=1)
    assert second_entered.is_set() is True


async def test_unconfigured_provider_is_passthrough() -> None:
    gate = provider_execution_gate_type()({"guangya_share": 1})
    both_entered = asyncio.Event()
    release = asyncio.Event()
    entered = 0

    async def run() -> None:
        nonlocal entered
        async with gate.hold("123_share"):
            entered += 1
            if entered == 2:
                both_entered.set()
            await release.wait()

    tasks = [asyncio.create_task(run()) for _ in range(2)]
    await asyncio.wait_for(both_entered.wait(), timeout=1)
    release.set()
    await asyncio.wait_for(asyncio.gather(*tasks), timeout=1)

    assert entered == 2


async def test_exception_releases_provider_permit() -> None:
    gate = provider_execution_gate_type()({"guangya_share": 1})

    with pytest.raises(RuntimeError, match="boom"):
        async with gate.hold("guangya_share"):
            raise RuntimeError("boom")

    async def enter_again() -> None:
        async with gate.hold("guangya_share"):
            return

    await asyncio.wait_for(enter_again(), timeout=1)


async def test_cancellation_releases_provider_permit() -> None:
    gate = provider_execution_gate_type()({"guangya_share": 1})
    entered = asyncio.Event()

    async def hold_until_cancelled() -> None:
        async with gate.hold("guangya_share"):
            entered.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(hold_until_cancelled())
    await asyncio.wait_for(entered.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    async with asyncio.timeout(1):
        async with gate.hold("guangya_share"):
            return
