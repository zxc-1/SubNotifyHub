from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace

import pytest

from core.services import hotlist as hotlist_service


@pytest.mark.asyncio
async def test_hotlist_service_start_respects_false_string_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        hotlist_service,
        "get_settings",
        lambda: SimpleNamespace(HOTLIST_ENABLED="false"),
    )

    async def _run_hotlist_daemon(*_args, **_kwargs):
        raise AssertionError("disabled hotlist service should not run daemon")

    runtime_module = ModuleType("douban_hotlist.runtime")
    runtime_module.run_hotlist_daemon = _run_hotlist_daemon
    package_module = ModuleType("douban_hotlist")
    monkeypatch.setitem(sys.modules, "douban_hotlist", package_module)
    monkeypatch.setitem(sys.modules, "douban_hotlist.runtime", runtime_module)

    class _Registry:
        async def create_task(self, *_args, **_kwargs):
            raise AssertionError("disabled hotlist service should not create task")

    service = hotlist_service.HotlistService(registry=_Registry())

    await service.start()

    assert service._task is None
