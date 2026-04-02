from __future__ import annotations

import importlib
from typing import Any

import pytest


@pytest.mark.asyncio
async def test_scan_cloud115_delegates_to_cloud115_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    module = importlib.import_module("services.dedup.services.scanner_sources")
    seen: dict[str, Any] = {}
    marker = object()

    async def _fake_adapter(
        scanner: Any,
        task_id: str,
        options: Any,
        progress_callback: Any = None,
    ) -> object:
        seen["scanner"] = scanner
        seen["task_id"] = task_id
        seen["options"] = options
        seen["progress_callback"] = progress_callback
        return marker

    monkeypatch.setattr(module, "scan_cloud115_source", _fake_adapter)

    scanner = object()
    options = object()
    progress_callback = object()

    result = await module.scan_cloud115(scanner, "task-cloud115", options, progress_callback)

    assert result is marker
    assert seen == {
        "scanner": scanner,
        "task_id": "task-cloud115",
        "options": options,
        "progress_callback": progress_callback,
    }


@pytest.mark.asyncio
async def test_scan_emby_delegates_to_emby_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    module = importlib.import_module("services.dedup.services.scanner_sources")
    seen: dict[str, Any] = {}
    marker = object()

    async def _fake_adapter(
        scanner: Any,
        task_id: str,
        options: Any,
        progress_callback: Any = None,
    ) -> object:
        seen["scanner"] = scanner
        seen["task_id"] = task_id
        seen["options"] = options
        seen["progress_callback"] = progress_callback
        return marker

    monkeypatch.setattr(module, "scan_emby_source", _fake_adapter)

    scanner = object()
    options = object()
    progress_callback = object()

    result = await module.scan_emby(scanner, "task-emby", options, progress_callback)

    assert result is marker
    assert seen == {
        "scanner": scanner,
        "task_id": "task-emby",
        "options": options,
        "progress_callback": progress_callback,
    }
