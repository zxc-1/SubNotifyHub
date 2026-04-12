from __future__ import annotations

import importlib
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest


def _raise_stale(name: str):
    def _raiser(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError(f"stale alias should not be used: {name}")

    return _raiser


def _raise_stale_async(name: str):
    async def _raiser(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError(f"stale alias should not be used: {name}")

    return _raiser


@pytest.mark.asyncio
async def test_scan_cloud115_uses_live_cloud115_adapter_module(monkeypatch: pytest.MonkeyPatch) -> None:
    wrapper_module = importlib.import_module("services.dedup.services.scanner_sources")
    adapter_module = importlib.import_module("services.dedup.services.scanner_sources_cloud115")
    services_package = importlib.import_module("services.dedup.services")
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

    stale_module = ModuleType("services.dedup.services.scanner_sources_cloud115")
    stale_module.scan_cloud115_source = _raise_stale_async("scanner_sources_cloud115.scan_cloud115_source")

    with monkeypatch.context() as scoped:
        scoped.setattr(adapter_module, "scan_cloud115_source", _fake_adapter)
        scoped.setattr(services_package, "scanner_sources_cloud115", stale_module)

        scanner = object()
        options = object()
        progress_callback = object()

        wrapper_module = importlib.reload(wrapper_module)
        result = await wrapper_module.scan_cloud115(scanner, "task-cloud115", options, progress_callback)

    importlib.reload(wrapper_module)

    assert result is marker
    assert seen == {
        "scanner": scanner,
        "task_id": "task-cloud115",
        "options": options,
        "progress_callback": progress_callback,
    }


@pytest.mark.asyncio
async def test_scan_emby_uses_live_emby_adapter_module(monkeypatch: pytest.MonkeyPatch) -> None:
    wrapper_module = importlib.import_module("services.dedup.services.scanner_sources")
    adapter_module = importlib.import_module("services.dedup.services.scanner_sources_emby")
    services_package = importlib.import_module("services.dedup.services")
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

    stale_module = ModuleType("services.dedup.services.scanner_sources_emby")
    stale_module.scan_emby_source = _raise_stale_async("scanner_sources_emby.scan_emby_source")

    with monkeypatch.context() as scoped:
        scoped.setattr(adapter_module, "scan_emby_source", _fake_adapter)
        scoped.setattr(services_package, "scanner_sources_emby", stale_module)

        scanner = object()
        options = object()
        progress_callback = object()

        wrapper_module = importlib.reload(wrapper_module)
        result = await wrapper_module.scan_emby(scanner, "task-emby", options, progress_callback)

    importlib.reload(wrapper_module)

    assert result is marker
    assert seen == {
        "scanner": scanner,
        "task_id": "task-emby",
        "options": options,
        "progress_callback": progress_callback,
    }


@pytest.mark.asyncio
async def test_scan_cloud115_source_uses_live_scanner_sources_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter_module = importlib.import_module("services.dedup.services.scanner_sources_cloud115")
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    services_package = importlib.import_module("services.dedup.services")
    bootstrap_module = importlib.import_module("services.dedup.bootstrap")
    progress_module = importlib.import_module("services.dedup.services.scanner_progress")
    seen: dict[str, Any] = {}

    async def _fake_scan_115_directory(
        scanner: Any,
        task_id: str,
        client: Any,
        current_cid: int,
        options: Any,
        directories_to_scan: list[int],
        files: list[Any],
        scanned_count: int,
        progress_callback: Any,
    ) -> int:
        seen["scanner"] = scanner
        seen["task_id"] = task_id
        seen["client"] = client
        seen["current_cid"] = current_cid
        seen["options"] = options
        seen["progress_callback"] = progress_callback
        return scanned_count

    stale_helpers = ModuleType("services.dedup.services.scanner_sources")
    stale_helpers._resolve_start_cid = _raise_stale("scanner_sources._resolve_start_cid")
    stale_helpers._scan_115_directory = _raise_stale_async("scanner_sources._scan_115_directory")

    async def _noop_check_pause(_scanner: Any, _task_id: str) -> None:
        return None

    fake_client = object()
    scanner = SimpleNamespace(_cancel_flags={})
    options = SimpleNamespace(scope_cid=123, recursive=False, path_filter=None, video_only=False)

    with monkeypatch.context() as scoped:
        scoped.setattr(helper_module, "_resolve_start_cid", lambda _options: 123)
        scoped.setattr(helper_module, "_scan_115_directory", _fake_scan_115_directory)
        scoped.setattr(bootstrap_module, "get_cloud115_client", lambda: fake_client)
        scoped.setattr(progress_module, "check_pause", _noop_check_pause)
        scoped.setattr(services_package, "scanner_sources", stale_helpers)

        result = await adapter_module.scan_cloud115_source(scanner, "task-cloud115", options)

    assert result == []
    assert seen == {
        "scanner": scanner,
        "task_id": "task-cloud115",
        "client": fake_client,
        "current_cid": 123,
        "options": options,
        "progress_callback": None,
    }


@pytest.mark.asyncio
async def test_scan_emby_source_uses_live_scanner_sources_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter_module = importlib.import_module("services.dedup.services.scanner_sources_emby")
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    services_package = importlib.import_module("services.dedup.services")
    progress_module = importlib.import_module("services.dedup.services.scanner_progress")
    seen: dict[str, Any] = {}

    class _FakeResponse:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {
                "Items": [
                    {
                        "Id": "emby-item-1",
                        "MediaSources": [
                            {
                                "Path": "/library/demo.mkv",
                                "Size": 321,
                            }
                        ],
                    }
                ],
                "TotalRecordCount": 1,
            }

    class _FakeHttp:
        async def get(self, url: str, *, params: dict[str, Any], timeout: float) -> _FakeResponse:
            seen["url"] = url
            seen["params"] = params
            seen["timeout"] = timeout
            return _FakeResponse()

    async def _fake_load_emby_context(_options: Any) -> tuple[Any, str, str, list[str], str | None]:
        return _FakeHttp(), "http://emby.local", "api-key", [], None

    def _fake_build_emby_params(api_key: str, start: int, limit: int, parent_id: str | None) -> dict[str, Any]:
        seen["build_args"] = (api_key, start, limit, parent_id)
        return {"api_key": api_key, "StartIndex": start, "Limit": limit}

    sentinel_media_file = object()

    def _fake_build_emby_media_file(item_id: str, path: str, size: int) -> object:
        seen["media_file_args"] = (item_id, path, size)
        return sentinel_media_file

    stale_helpers = ModuleType("services.dedup.services.scanner_sources")
    stale_helpers._load_emby_context = _raise_stale_async("scanner_sources._load_emby_context")
    stale_helpers._build_emby_params = _raise_stale("scanner_sources._build_emby_params")
    stale_helpers._consume_emby_items = _raise_stale_async("scanner_sources._consume_emby_items")

    async def _noop_check_pause(_scanner: Any, _task_id: str) -> None:
        return None

    scanner = SimpleNamespace(_cancel_flags={})
    options = SimpleNamespace(path_filter=None, video_only=False)

    with monkeypatch.context() as scoped:
        scoped.setattr(helper_module, "_load_emby_context", _fake_load_emby_context)
        scoped.setattr(helper_module, "_build_emby_params", _fake_build_emby_params)
        scoped.setattr(helper_module, "_build_emby_media_file", _fake_build_emby_media_file)
        scoped.setattr(progress_module, "check_pause", _noop_check_pause)
        scoped.setattr(services_package, "scanner_sources", stale_helpers)

        result = await adapter_module.scan_emby_source(scanner, "task-emby", options)

    assert result == [sentinel_media_file]
    assert seen["build_args"] == ("api-key", 0, 200, None)
    assert seen["media_file_args"] == ("emby-item-1", "/library/demo.mkv", 321)
    assert seen["url"] == "http://emby.local/Items"
    assert seen["params"] == {"api_key": "api-key", "StartIndex": 0, "Limit": 200}
    assert seen["timeout"] == 60.0
