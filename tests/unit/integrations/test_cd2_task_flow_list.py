from __future__ import annotations

import pytest

from integrations.cd2_task_flow import _call_list_method


class _InternalTypeErrorListMethod:
    def __init__(self) -> None:
        self.calls: list[bool | None] = []

    async def __call__(self, async_=None):
        self.calls.append(async_)
        raise TypeError("internal list typeerror")


@pytest.mark.asyncio
async def test_call_list_method_does_not_mask_internal_typeerror_as_legacy_signature() -> None:
    method = _InternalTypeErrorListMethod()

    with pytest.raises(TypeError, match="internal list typeerror"):
        await _call_list_method(method)

    assert method.calls == [True]


class _LegacyListMethod:
    def __init__(self) -> None:
        self.calls: list[bool | None] = []

    async def __call__(self):
        self.calls.append(None)
        return ["ok"]


@pytest.mark.asyncio
async def test_call_list_method_falls_back_for_legacy_signature_typeerror() -> None:
    method = _LegacyListMethod()

    result = await _call_list_method(method)

    assert result == ["ok"]
    assert method.calls == [None]
