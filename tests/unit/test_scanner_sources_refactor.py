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
        directories_to_scan: list[tuple[int, str]],
        files: list[Any],
        scanned_count: int,
        progress_callback: Any,
        current_path: str,
    ) -> int:
        seen["scanner"] = scanner
        seen["task_id"] = task_id
        seen["client"] = client
        seen["current_cid"] = current_cid
        seen["options"] = options
        seen["progress_callback"] = progress_callback
        seen["current_path"] = current_path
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
        "current_path": "",
    }


@pytest.mark.asyncio
async def test_scan_cloud115_source_still_skips_when_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter_module = importlib.import_module("services.dedup.services.scanner_sources_cloud115")
    bootstrap_module = importlib.import_module("services.dedup.bootstrap")
    scanner = SimpleNamespace(_cancel_flags={})
    options = SimpleNamespace(scope_cid=0, recursive=True, path_filter=None, video_only=False)

    monkeypatch.setattr(bootstrap_module, "get_cloud115_client", lambda: None)

    assert await adapter_module.scan_cloud115_source(scanner, "task-cloud115-unconfigured", options) == []


@pytest.mark.asyncio
async def test_scan_cloud115_source_preserves_recursive_directory_path(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter_module = importlib.import_module("services.dedup.services.scanner_sources_cloud115")
    bootstrap_module = importlib.import_module("services.dedup.bootstrap")
    progress_module = importlib.import_module("services.dedup.services.scanner_progress")

    class _FakeClient:
        async def fs_list_folders(self, *, cid: int, offset: int, limit: int) -> dict[str, Any]:
            assert (offset, limit) == (0, 1000)
            items_by_cid = {
                0: [{"cid": "10", "n": "emby"}],
                10: [{"cid": "20", "n": "Movies"}],
                20: [{"fid": "30", "n": "Movie.mkv", "pc": "pick-30", "s": 1024}],
            }
            return {"data": items_by_cid[cid]}

    async def _noop_check_pause(_scanner: Any, _task_id: str) -> None:
        return None

    monkeypatch.setattr(bootstrap_module, "get_cloud115_client", lambda: _FakeClient())
    monkeypatch.setattr(progress_module, "check_pause", _noop_check_pause)

    files = await adapter_module.scan_cloud115_source(
        SimpleNamespace(_cancel_flags={}),
        "task-cloud115-recursive-path",
        SimpleNamespace(scope_cid=0, recursive=True, path_filter=None, video_only=False),
    )

    assert len(files) == 1
    assert files[0].file_id == "30"
    assert files[0].path == "/emby/Movies/Movie.mkv"


@pytest.mark.asyncio
async def test_scan_cloud115_source_descends_through_path_filter_ancestors(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter_module = importlib.import_module("services.dedup.services.scanner_sources_cloud115")
    bootstrap_module = importlib.import_module("services.dedup.bootstrap")
    progress_module = importlib.import_module("services.dedup.services.scanner_progress")

    class _FakeClient:
        async def fs_list_folders(self, *, cid: int, offset: int, limit: int) -> dict[str, Any]:
            assert (offset, limit) == (0, 1000)
            items_by_cid = {
                0: [{"cid": "10", "n": "emby"}],
                10: [{"cid": "20", "n": "Movies"}],
                20: [{"fid": "30", "n": "Movie.mkv", "s": 1024}],
            }
            return {"data": items_by_cid[cid]}

    async def _noop_check_pause(_scanner: Any, _task_id: str) -> None:
        return None

    monkeypatch.setattr(bootstrap_module, "get_cloud115_client", lambda: _FakeClient())
    monkeypatch.setattr(progress_module, "check_pause", _noop_check_pause)

    files = await adapter_module.scan_cloud115_source(
        SimpleNamespace(_cancel_flags={}),
        "task-cloud115-filtered-path",
        SimpleNamespace(scope_cid=0, recursive=True, path_filter="/emby/Movies", video_only=False),
    )

    assert [file.path for file in files] == ["/emby/Movies/Movie.mkv"]


def test_resolve_start_cid_rejects_negative_scope_cid() -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")

    assert helper_module._resolve_start_cid(SimpleNamespace(scope_cid="-1")) == 0


@pytest.mark.asyncio
async def test_consume_115_items_skips_non_dict_items_and_continues(monkeypatch: pytest.MonkeyPatch) -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    file_info = SimpleNamespace(
        file_id="file-1",
        is_directory=False,
        name="movie.mkv",
        path="/library/movie.mkv",
    )
    files: list[Any] = []

    def _fake_parse_115_item(_scanner: Any, item: dict[str, Any], parent_cid: int, parent_path: str) -> Any:
        assert isinstance(item, dict)
        assert parent_cid == 7
        assert parent_path == ""
        return file_info

    monkeypatch.setattr(helper_module, "parse_115_item", _fake_parse_115_item)
    monkeypatch.setattr(helper_module, "_enrich_media_file", lambda _file_info: None)

    scanned = await helper_module._consume_115_items(
        scanner=SimpleNamespace(),
        task_id="task-115",
        options=SimpleNamespace(recursive=True, path_filter=None, video_only=False),
        items=["invalid", {"fid": "file-1"}],
        current_cid=7,
        directories_to_scan=[],
        files=files,
        scanned_count=0,
        progress_callback=None,
    )

    assert scanned == 1
    assert files == [file_info]


@pytest.mark.asyncio
async def test_scan_115_directory_rejects_nested_non_list_items_payload() -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")

    class _FakeClient:
        async def fs_list_folders(self, *, cid: int, offset: int, limit: int) -> dict[str, Any]:
            assert (cid, offset, limit) == (7, 0, 1000)
            return {"data": {"data": {"fid": "file-1"}}}

    with pytest.raises(ValueError, match="Cloud115 fs_list_folders data"):
        await helper_module._scan_115_directory(
            scanner=SimpleNamespace(),
            task_id="task-115",
            client=_FakeClient(),
            current_cid=7,
            options=SimpleNamespace(recursive=True, path_filter=None, video_only=False),
            directories_to_scan=[],
            files=[],
            scanned_count=0,
            progress_callback=None,
        )


@pytest.mark.asyncio
async def test_scan_115_directory_rejects_outer_non_list_items_payload() -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")

    class _FakeClient:
        async def fs_list_folders(self, *, cid: int, offset: int, limit: int) -> dict[str, Any]:
            assert (cid, offset, limit) == (7, 0, 1000)
            return {"data": "oops"}

    with pytest.raises(ValueError, match="Cloud115 fs_list_folders data"):
        await helper_module._scan_115_directory(
            scanner=SimpleNamespace(),
            task_id="task-115",
            client=_FakeClient(),
            current_cid=7,
            options=SimpleNamespace(recursive=True, path_filter=None, video_only=False),
            directories_to_scan=[],
            files=[],
            scanned_count=0,
            progress_callback=None,
        )


def test_parse_115_item_treats_string_false_is_dir_as_file() -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")

    file_info = helper_module.parse_115_item(
        SimpleNamespace(),
        {
            "fid": "file-1",
            "n": "movie.mkv",
            "path": "/library/movie.mkv",
            "is_dir": "false",
        },
    )

    assert file_info.is_directory is False


def test_parse_115_item_uses_path_basename_when_name_missing() -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")

    file_info = helper_module.parse_115_item(
        SimpleNamespace(),
        {
            "fid": "file-1",
            "path": "/library/movie.mkv",
            "is_dir": False,
        },
    )

    assert file_info.name == "movie.mkv"


@pytest.mark.asyncio
async def test_consume_115_items_skips_files_without_file_id(monkeypatch: pytest.MonkeyPatch) -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    files: list[Any] = []

    monkeypatch.setattr(helper_module, "_enrich_media_file", lambda _file_info: None)

    scanned = await helper_module._consume_115_items(
        scanner=SimpleNamespace(),
        task_id="task-115",
        options=SimpleNamespace(recursive=True, path_filter=None, video_only=True),
        items=[{"n": "movie.mkv", "path": "/library/movie.mkv", "is_dir": False}],
        current_cid=7,
        directories_to_scan=[],
        files=files,
        scanned_count=0,
        progress_callback=None,
    )

    assert scanned == 0
    assert files == []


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
    assert seen["build_args"] == ("api-key", 0, 1000, None)
    assert seen["media_file_args"] == ("emby-item-1", "/library/demo.mkv", 321)
    assert seen["url"] == "http://emby.local/Items"
    assert seen["params"] == {"api_key": "api-key", "StartIndex": 0, "Limit": 1000}
    assert seen["timeout"] == 60.0


@pytest.mark.asyncio
async def test_scan_emby_source_rejects_non_object_items_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter_module = importlib.import_module("services.dedup.services.scanner_sources_emby")
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    progress_module = importlib.import_module("services.dedup.services.scanner_progress")
    scanner = SimpleNamespace(_cancel_flags={})
    options = SimpleNamespace(path_filter=None, video_only=False)
    seen: dict[str, int] = {"consume": 0}

    class _FakeResponse:
        status_code = 200

        def json(self) -> list[str]:
            return ["not", "object"]

    class _FakeHttp:
        async def get(self, url: str, *, params: dict[str, Any], timeout: float) -> _FakeResponse:
            return _FakeResponse()

    async def _fake_load_emby_context(_options: Any) -> tuple[Any, str, str, list[str], str | None]:
        return _FakeHttp(), "http://emby.local", "api-key", [], None

    def _fake_build_emby_params(api_key: str, start: int, limit: int, parent_id: str | None) -> dict[str, Any]:
        return {"api_key": api_key, "StartIndex": start, "Limit": limit}

    async def _fake_consume_emby_items(*_args: Any, **_kwargs: Any) -> int:
        seen["consume"] += 1
        return 0

    async def _noop_check_pause(_scanner: Any, _task_id: str) -> None:
        return None

    monkeypatch.setattr(helper_module, "_load_emby_context", _fake_load_emby_context)
    monkeypatch.setattr(helper_module, "_build_emby_params", _fake_build_emby_params)
    monkeypatch.setattr(helper_module, "_consume_emby_items", _fake_consume_emby_items)
    monkeypatch.setattr(progress_module, "check_pause", _noop_check_pause)

    result = await adapter_module.scan_emby_source(scanner, "task-emby", options)

    assert result == []
    assert seen["consume"] == 0


@pytest.mark.asyncio
async def test_scan_emby_source_rejects_non_list_items_field(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter_module = importlib.import_module("services.dedup.services.scanner_sources_emby")
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    progress_module = importlib.import_module("services.dedup.services.scanner_progress")
    scanner = SimpleNamespace(_cancel_flags={})
    options = SimpleNamespace(path_filter=None, video_only=False)
    seen: dict[str, int] = {"consume": 0}

    class _FakeResponse:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {"Items": {"Id": "emby-item-1"}, "TotalRecordCount": 1}

    class _FakeHttp:
        async def get(self, url: str, *, params: dict[str, Any], timeout: float) -> _FakeResponse:
            return _FakeResponse()

    async def _fake_load_emby_context(_options: Any) -> tuple[Any, str, str, list[str], str | None]:
        return _FakeHttp(), "http://emby.local", "api-key", [], None

    def _fake_build_emby_params(api_key: str, start: int, limit: int, parent_id: str | None) -> dict[str, Any]:
        return {"api_key": api_key, "StartIndex": start, "Limit": limit}

    async def _fake_consume_emby_items(*_args: Any, **_kwargs: Any) -> int:
        seen["consume"] += 1
        return 0

    async def _noop_check_pause(_scanner: Any, _task_id: str) -> None:
        return None

    monkeypatch.setattr(helper_module, "_load_emby_context", _fake_load_emby_context)
    monkeypatch.setattr(helper_module, "_build_emby_params", _fake_build_emby_params)
    monkeypatch.setattr(helper_module, "_consume_emby_items", _fake_consume_emby_items)
    monkeypatch.setattr(progress_module, "check_pause", _noop_check_pause)

    result = await adapter_module.scan_emby_source(scanner, "task-emby", options)

    assert result == []
    assert seen["consume"] == 0


@pytest.mark.asyncio
async def test_scan_emby_source_stops_when_requested_library_cannot_be_resolved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter_module = importlib.import_module("services.dedup.services.scanner_sources_emby")
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    progress_module = importlib.import_module("services.dedup.services.scanner_progress")
    scanner = SimpleNamespace(_cancel_flags={})
    options = SimpleNamespace(path_filter=None, video_only=False, emby_library="Movies")
    seen: dict[str, int] = {"items_requests": 0}

    class _FakeResponse:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {"Items": [], "TotalRecordCount": 0}

    class _FakeHttp:
        async def get(self, url: str, *, params: dict[str, Any], timeout: float) -> _FakeResponse:
            seen["items_requests"] += 1
            return _FakeResponse()

    async def _fake_load_emby_context(_options: Any) -> tuple[Any, str, str, list[str], str | None]:
        return _FakeHttp(), "http://emby.local", "api-key", [], None

    def _fake_build_emby_params(api_key: str, start: int, limit: int, parent_id: str | None) -> dict[str, Any]:
        return {"api_key": api_key, "StartIndex": start, "Limit": limit}

    async def _noop_check_pause(_scanner: Any, _task_id: str) -> None:
        return None

    monkeypatch.setattr(helper_module, "_load_emby_context", _fake_load_emby_context)
    monkeypatch.setattr(helper_module, "_build_emby_params", _fake_build_emby_params)
    monkeypatch.setattr(progress_module, "check_pause", _noop_check_pause)

    result = await adapter_module.scan_emby_source(scanner, "task-emby", options)

    assert result == []
    assert seen["items_requests"] == 0


@pytest.mark.asyncio
async def test_load_emby_context_rejects_non_list_library_locations(monkeypatch: pytest.MonkeyPatch) -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    http_module = importlib.import_module("core.http")
    settings_module = importlib.import_module("settings.runtime")

    class _FakeResponse:
        status_code = 200

        def json(self) -> list[dict[str, Any]]:
            return [{"Name": "Movies", "Locations": "/media/movies"}]

    class _FakeHttp:
        async def get(self, url: str, *, params: dict[str, Any], timeout: float) -> _FakeResponse:
            return _FakeResponse()

    async def _fake_get_http_client() -> _FakeHttp:
        return _FakeHttp()

    monkeypatch.setattr(http_module, "get_http_client", _fake_get_http_client)
    monkeypatch.setattr(
        settings_module,
        "get_settings",
        lambda: SimpleNamespace(EMBY_BASE_URL="http://emby.local", EMBY_API_KEY="api-key"),
    )

    http, base, api_key, locations, parent_id = await helper_module._load_emby_context(SimpleNamespace(emby_library="Movies"))

    assert isinstance(http, _FakeHttp)
    assert base == "http://emby.local"
    assert api_key == "api-key"
    assert locations == []
    assert parent_id is None


@pytest.mark.asyncio
async def test_load_emby_context_filters_non_string_library_locations(monkeypatch: pytest.MonkeyPatch) -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    http_module = importlib.import_module("core.http")
    settings_module = importlib.import_module("settings.runtime")

    class _FakeResponse:
        status_code = 200

        def json(self) -> list[dict[str, Any]]:
            return [{"Name": "Movies", "Locations": [123, " /media/movies ", " "]}]

    class _FakeHttp:
        async def get(self, url: str, *, params: dict[str, Any], timeout: float) -> _FakeResponse:
            return _FakeResponse()

    async def _fake_get_http_client() -> _FakeHttp:
        return _FakeHttp()

    monkeypatch.setattr(http_module, "get_http_client", _fake_get_http_client)
    monkeypatch.setattr(
        settings_module,
        "get_settings",
        lambda: SimpleNamespace(EMBY_BASE_URL="http://emby.local", EMBY_API_KEY="api-key"),
    )

    _http, _base, _api_key, locations, parent_id = await helper_module._load_emby_context(SimpleNamespace(emby_library="Movies"))

    assert locations == ["/media/movies"]
    assert parent_id is None


@pytest.mark.asyncio
async def test_load_emby_context_rejects_non_scalar_library_parent_id(monkeypatch: pytest.MonkeyPatch) -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    http_module = importlib.import_module("core.http")
    settings_module = importlib.import_module("settings.runtime")

    class _FakeResponse:
        status_code = 200

        def json(self) -> list[dict[str, Any]]:
            return [{"Name": "Movies", "ItemId": {"bad": "id"}, "Locations": ["/media/movies"]}]

    class _FakeHttp:
        async def get(self, url: str, *, params: dict[str, Any], timeout: float) -> _FakeResponse:
            return _FakeResponse()

    async def _fake_get_http_client() -> _FakeHttp:
        return _FakeHttp()

    monkeypatch.setattr(http_module, "get_http_client", _fake_get_http_client)
    monkeypatch.setattr(
        settings_module,
        "get_settings",
        lambda: SimpleNamespace(EMBY_BASE_URL="http://emby.local", EMBY_API_KEY="api-key"),
    )

    _http, _base, _api_key, locations, parent_id = await helper_module._load_emby_context(SimpleNamespace(emby_library="Movies"))

    assert locations == ["/media/movies"]
    assert parent_id is None


def test_path_matches_library_requires_directory_boundary() -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")

    assert helper_module._path_matches_library("/media/movies/movie.mkv", ["/media/movies"], None) is True
    assert helper_module._path_matches_library("/media/movies2/movie.mkv", ["/media/movies"], None) is False


@pytest.mark.asyncio
async def test_consume_emby_items_falls_back_to_item_path_for_invalid_media_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    built: list[tuple[str, str, int]] = []
    files: list[object] = []
    sentinel = object()

    def _fake_build_emby_media_file(item_id: str, path: str, size: int) -> object:
        built.append((item_id, path, size))
        return sentinel

    monkeypatch.setattr(helper_module, "_build_emby_media_file", _fake_build_emby_media_file)

    scanned = await helper_module._consume_emby_items(
        scanner=SimpleNamespace(),
        task_id="task-emby",
        options=SimpleNamespace(path_filter=None, video_only=True),
        items=[{"Id": "emby-item-1", "Path": "/library/movie.mkv", "MediaSources": "invalid"}],
        locations=[],
        parent_id=None,
        files=files,
        scanned_count=0,
        progress_callback=None,
    )

    assert scanned == 1
    assert files == [sentinel]
    assert built == [("emby-item-1", "/library/movie.mkv", 0)]


@pytest.mark.asyncio
async def test_consume_emby_items_falls_back_when_media_sources_list_has_no_objects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    built: list[tuple[str, str, int]] = []
    files: list[object] = []
    sentinel = object()

    def _fake_build_emby_media_file(item_id: str, path: str, size: int) -> object:
        built.append((item_id, path, size))
        return sentinel

    monkeypatch.setattr(helper_module, "_build_emby_media_file", _fake_build_emby_media_file)

    scanned = await helper_module._consume_emby_items(
        scanner=SimpleNamespace(),
        task_id="task-emby",
        options=SimpleNamespace(path_filter=None, video_only=True),
        items=[{"Id": "emby-item-1", "Path": "/library/movie.mkv", "MediaSources": ["invalid"]}],
        locations=[],
        parent_id=None,
        files=files,
        scanned_count=0,
        progress_callback=None,
    )

    assert scanned == 1
    assert files == [sentinel]
    assert built == [("emby-item-1", "/library/movie.mkv", 0)]


@pytest.mark.asyncio
async def test_scan_emby_source_still_skips_when_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter_module = importlib.import_module("services.dedup.services.scanner_sources_emby")
    helper_module = importlib.import_module("services.dedup.services.scanner_sources")
    scanner = SimpleNamespace(_cancel_flags={})
    options = SimpleNamespace(path_filter=None, video_only=False)

    async def _fake_load_emby_context(_options: Any) -> tuple[Any, str, str, list[str], str | None]:
        return None, "", "", [], None

    monkeypatch.setattr(helper_module, "_load_emby_context", _fake_load_emby_context)

    assert await adapter_module.scan_emby_source(scanner, "task-emby-unconfigured", options) == []
