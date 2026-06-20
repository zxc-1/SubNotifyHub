from __future__ import annotations

import pytest

from integrations.cd2_task_flow import _call_task_method


class _InternalTypeErrorTaskMethod:
    def __init__(self) -> None:
        self.calls: list[tuple[object | None, bool | None]] = []

    async def __call__(self, task_id=None, async_=None):
        self.calls.append((task_id, async_))
        raise TypeError("internal task typeerror")


@pytest.mark.asyncio
async def test_call_task_method_does_not_mask_internal_typeerror_as_legacy_signature() -> None:
    method = _InternalTypeErrorTaskMethod()

    with pytest.raises(TypeError, match="internal task typeerror"):
        await _call_task_method(method, "task-1")

    assert method.calls == [("task-1", True)]


class _LegacyTaskMethod:
    def __init__(self) -> None:
        self.calls: list[tuple[object | None, bool | None]] = []

    async def __call__(self, *, task_id=None, async_=None):
        self.calls.append((task_id, async_))
        return {"task_id": task_id}


@pytest.mark.asyncio
async def test_call_task_method_falls_back_for_legacy_signature_typeerror() -> None:
    method = _LegacyTaskMethod()

    result = await _call_task_method(method, "task-2")

    assert result == {"task_id": "task-2"}
    assert method.calls == [("task-2", True)]
