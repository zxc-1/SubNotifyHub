from __future__ import annotations

import importlib
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest


def _make_scanner():
    from services.dedup.services.scanner import MediaScanner

    return MediaScanner.__new__(MediaScanner)


def _raise_stale(name: str):
    def _raiser(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError(f"stale alias should not be used: {name}")

    return _raiser


def _raise_stale_async(name: str):
    async def _raiser(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError(f"stale alias should not be used: {name}")

    return _raiser


def test_pr15_exact_name_modules_exist() -> None:
    scanner_control = importlib.import_module("services.dedup.services.scanner_control")
    scanner_progress = importlib.import_module("services.dedup.services.scanner_progress")
    scanner_collect = importlib.import_module("services.dedup.services.scanner_collect")
    scanner_grouping = importlib.import_module("services.dedup.services.scanner_grouping")
    scanner_sources = importlib.import_module("services.dedup.services.scanner_sources")
    scanner_finalize = importlib.import_module("services.dedup.services.scanner_finalize")

    assert callable(getattr(scanner_control, "start_scan", None))
    assert callable(getattr(scanner_control, "cancel_task", None))
    assert callable(getattr(scanner_progress, "get_estimated_remaining_time", None))
    assert callable(getattr(scanner_collect, "collect_files", None))
    assert callable(getattr(scanner_grouping, "group_duplicates", None))
    assert callable(getattr(scanner_sources, "scan_cloud115", None))
    assert callable(getattr(scanner_finalize, "run_scan", None))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("module_name", "func_name", "method_name", "args", "kwargs"),
    [
        ("scanner_control", "start_scan", "start_scan", ("options", "callback"), {}),
        ("scanner_control", "get_task_status", "get_task_status", ("task-1",), {}),
        ("scanner_control", "cancel_task", "cancel_task", ("task-1",), {}),
        ("scanner_control", "pause_task", "pause_task", ("task-1",), {}),
        ("scanner_control", "resume_task", "resume_task", ("task-1",), {}),
        ("scanner_control", "get_last_scan_time", "get_last_scan_time", ("115",), {}),
        ("scanner_collect", "update_incremental_state", "_update_incremental_state", ("task-1", "115", []), {}),
        ("scanner_collect", "collect_files", "_collect_files", ("task-1", "options"), {"progress_callback": "cb"}),
        ("scanner_grouping", "group_duplicates", "_group_duplicates", ("task-1", [], "options"), {"progress_callback": "cb"}),
        ("scanner_sources", "scan_cloud115", "_scan_cloud115", ("task-1", "options"), {"progress_callback": "cb"}),
        ("scanner_sources", "scan_emby", "_scan_emby", ("task-1", "options"), {"progress_callback": "cb"}),
        ("scanner_finalize", "get_results", "get_results", ("task-1",), {}),
        ("scanner_finalize", "get_duplicate_groups", "get_duplicate_groups", (), {"task_id": "task-1"}),
        ("scanner_finalize", "run_scan", "_run_scan", ("task-1", "options"), {"progress_callback": "cb"}),
    ],
)
async def test_media_scanner_async_wrappers_delegate(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    func_name: str,
    method_name: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> None:
    scanner = _make_scanner()
    target_module = importlib.import_module(f"services.dedup.services.{module_name}")
    seen: dict[str, Any] = {}
    marker = object()

    async def _fake_impl(*call_args: Any, **call_kwargs: Any) -> object:
        seen["args"] = call_args
        seen["kwargs"] = call_kwargs
        return marker

    monkeypatch.setattr(target_module, func_name, _fake_impl)

    result = await getattr(scanner, method_name)(*args, **kwargs)

    assert result is marker
    assert seen["args"][0] is scanner
    assert seen["args"][1:] == args
    assert seen["kwargs"] == kwargs


@pytest.mark.parametrize(
    ("module_name", "func_name", "method_name", "args", "kwargs"),
    [
        ("scanner_progress", "get_estimated_remaining_time", "get_estimated_remaining_time", ("task-1",), {}),
        ("scanner_progress", "update_estimated_time", "_update_estimated_time", ("task-1", 3, 9), {}),
        ("scanner_grouping", "create_duplicate_group", "_create_duplicate_group", ([],), {"match_type": "exact", "is_exact_duplicate": True}),
        ("scanner_grouping", "extract_media_title", "_extract_media_title", ([],), {}),
        ("scanner_sources", "parse_115_item", "_parse_115_item", ({},), {"parent_cid": 7}),
    ],
)
def test_media_scanner_sync_wrappers_delegate(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    func_name: str,
    method_name: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> None:
    scanner = _make_scanner()
    target_module = importlib.import_module(f"services.dedup.services.{module_name}")
    seen: dict[str, Any] = {}
    marker = object()

    def _fake_impl(*call_args: Any, **call_kwargs: Any) -> object:
        seen["args"] = call_args
        seen["kwargs"] = call_kwargs
        return marker

    monkeypatch.setattr(target_module, func_name, _fake_impl)

    result = getattr(scanner, method_name)(*args, **kwargs)

    assert result is marker
    assert seen["args"][0] is scanner
    assert seen["args"][1:] == args
    assert seen["kwargs"] == kwargs


@pytest.mark.asyncio
async def test_media_scanner_source_wrappers_use_live_scanner_sources_module(monkeypatch: pytest.MonkeyPatch) -> None:
    scanner = _make_scanner()
    sources_module = importlib.import_module("services.dedup.services.scanner_sources")
    services_package = importlib.import_module("services.dedup.services")
    seen: dict[str, Any] = {}
    cloud_marker = object()
    emby_marker = object()
    parse_marker = object()

    async def _fake_scan_cloud115(*call_args: Any, **call_kwargs: Any) -> object:
        seen["cloud_args"] = call_args
        seen["cloud_kwargs"] = call_kwargs
        return cloud_marker

    async def _fake_scan_emby(*call_args: Any, **call_kwargs: Any) -> object:
        seen["emby_args"] = call_args
        seen["emby_kwargs"] = call_kwargs
        return emby_marker

    def _fake_parse_115_item(*call_args: Any, **call_kwargs: Any) -> object:
        seen["parse_args"] = call_args
        seen["parse_kwargs"] = call_kwargs
        return parse_marker

    stale_sources = ModuleType("services.dedup.services.scanner_sources")
    stale_sources.scan_cloud115 = _raise_stale_async("scanner_sources.scan_cloud115")
    stale_sources.scan_emby = _raise_stale_async("scanner_sources.scan_emby")
    stale_sources.parse_115_item = _raise_stale("scanner_sources.parse_115_item")

    with monkeypatch.context() as scoped:
        scoped.setattr(sources_module, "scan_cloud115", _fake_scan_cloud115)
        scoped.setattr(sources_module, "scan_emby", _fake_scan_emby)
        scoped.setattr(sources_module, "parse_115_item", _fake_parse_115_item)
        scoped.setattr(services_package, "scanner_sources", stale_sources)

        cloud_result = await scanner._scan_cloud115("task-cloud", "options-cloud", progress_callback="cb-cloud")
        emby_result = await scanner._scan_emby("task-emby", "options-emby", progress_callback="cb-emby")
        parse_result = scanner._parse_115_item({"fid": "1"}, parent_cid=7)

    assert cloud_result is cloud_marker
    assert seen["cloud_args"] == (scanner, "task-cloud", "options-cloud")
    assert seen["cloud_kwargs"] == {"progress_callback": "cb-cloud"}
    assert emby_result is emby_marker
    assert seen["emby_args"] == (scanner, "task-emby", "options-emby")
    assert seen["emby_kwargs"] == {"progress_callback": "cb-emby"}
    assert parse_result is parse_marker
    assert seen["parse_args"] == (scanner, {"fid": "1"})
    assert seen["parse_kwargs"] == {"parent_cid": 7}


@pytest.mark.asyncio
async def test_scanner_collect_uses_live_scanner_sources_module(monkeypatch: pytest.MonkeyPatch) -> None:
    collect_module = importlib.import_module("services.dedup.services.scanner_collect")
    sources_module = importlib.import_module("services.dedup.services.scanner_sources")
    services_package = importlib.import_module("services.dedup.services")
    seen: dict[str, Any] = {}

    async def _fake_scan_cloud115(*call_args: Any, **call_kwargs: Any) -> list[str]:
        seen["cloud_args"] = call_args
        seen["cloud_kwargs"] = call_kwargs
        return ["cloud"]

    async def _fake_scan_emby(*call_args: Any, **call_kwargs: Any) -> list[str]:
        seen["emby_args"] = call_args
        seen["emby_kwargs"] = call_kwargs
        return ["emby"]

    stale_sources = ModuleType("services.dedup.services.scanner_sources")
    stale_sources.scan_cloud115 = _raise_stale_async("scanner_sources.scan_cloud115")
    stale_sources.scan_emby = _raise_stale_async("scanner_sources.scan_emby")

    scanner = object()
    options = SimpleNamespace(target="all")

    with monkeypatch.context() as scoped:
        scoped.setattr(sources_module, "scan_cloud115", _fake_scan_cloud115)
        scoped.setattr(sources_module, "scan_emby", _fake_scan_emby)
        scoped.setattr(services_package, "scanner_sources", stale_sources)

        collect_module = importlib.reload(collect_module)
        result = await collect_module._scan_by_target(scanner, "task-all", options, "cb-all")

    importlib.reload(collect_module)

    assert result == ["cloud", "emby"]
    assert seen["cloud_args"] == (scanner, "task-all", options, "cb-all")
    assert seen["cloud_kwargs"] == {}
    assert seen["emby_args"] == (scanner, "task-all", options, "cb-all")
    assert seen["emby_kwargs"] == {}


@pytest.mark.asyncio
async def test_media_scanner_collect_wrappers_use_live_scanner_collect_module(monkeypatch: pytest.MonkeyPatch) -> None:
    scanner = _make_scanner()
    collect_module = importlib.import_module("services.dedup.services.scanner_collect")
    services_package = importlib.import_module("services.dedup.services")
    seen: dict[str, Any] = {}
    update_marker = object()
    collect_marker = (["file"], object())

    async def _fake_update_incremental_state(*call_args: Any, **call_kwargs: Any) -> object:
        seen["update_args"] = call_args
        seen["update_kwargs"] = call_kwargs
        return update_marker

    async def _fake_collect_files(*call_args: Any, **call_kwargs: Any) -> object:
        seen["collect_args"] = call_args
        seen["collect_kwargs"] = call_kwargs
        return collect_marker

    stale_collect = ModuleType("services.dedup.services.scanner_collect")
    stale_collect.update_incremental_state = _raise_stale_async("scanner_collect.update_incremental_state")
    stale_collect.collect_files = _raise_stale_async("scanner_collect.collect_files")

    with monkeypatch.context() as scoped:
        scoped.setattr(collect_module, "update_incremental_state", _fake_update_incremental_state)
        scoped.setattr(collect_module, "collect_files", _fake_collect_files)
        scoped.setattr(services_package, "scanner_collect", stale_collect)

        update_result = await scanner._update_incremental_state("task-update", "115", [])
        collect_result = await scanner._collect_files("task-collect", "options-collect", progress_callback="cb-collect")

    assert update_result is update_marker
    assert seen["update_args"] == (scanner, "task-update", "115", [])
    assert seen["update_kwargs"] == {}
    assert collect_result is collect_marker
    assert seen["collect_args"] == (scanner, "task-collect", "options-collect")
    assert seen["collect_kwargs"] == {"progress_callback": "cb-collect"}


@pytest.mark.asyncio
async def test_media_scanner_start_scan_uses_live_scanner_control_module(monkeypatch: pytest.MonkeyPatch) -> None:
    scanner = _make_scanner()
    control_module = importlib.import_module("services.dedup.services.scanner_control")
    services_package = importlib.import_module("services.dedup.services")
    seen: dict[str, Any] = {}
    options = SimpleNamespace(scan_target="all", scan_paths=["/tmp/demo"])

    async def _fake_start_scan(*call_args: Any, **call_kwargs: Any) -> str:
        seen["args"] = call_args
        seen["kwargs"] = call_kwargs
        return "task-start"

    stale_control = ModuleType("services.dedup.services.scanner_control")
    stale_control.start_scan = _raise_stale_async("scanner_control.start_scan")

    with monkeypatch.context() as scoped:
        scoped.setattr(control_module, "start_scan", _fake_start_scan)
        scoped.setattr(services_package, "scanner_control", stale_control)

        result = await scanner.start_scan(options, progress_callback="cb-start")

    assert result == "task-start"
    assert seen["args"] == (scanner, options, "cb-start")
    assert seen["kwargs"] == {}


@pytest.mark.asyncio
async def test_media_scanner_run_scan_uses_live_scanner_finalize_module(monkeypatch: pytest.MonkeyPatch) -> None:
    scanner = _make_scanner()
    finalize_module = importlib.import_module("services.dedup.services.scanner_finalize")
    services_package = importlib.import_module("services.dedup.services")
    seen: dict[str, Any] = {}
    marker = object()

    async def _fake_run_scan(*call_args: Any, **call_kwargs: Any) -> object:
        seen["args"] = call_args
        seen["kwargs"] = call_kwargs
        return marker

    stale_finalize = ModuleType("services.dedup.services.scanner_finalize")
    stale_finalize.run_scan = _raise_stale_async("scanner_finalize.run_scan")

    with monkeypatch.context() as scoped:
        scoped.setattr(finalize_module, "run_scan", _fake_run_scan)
        scoped.setattr(services_package, "scanner_finalize", stale_finalize)

        result = await scanner._run_scan("task-run", "options-run", progress_callback="cb-run")

    assert result is marker
    assert seen["args"] == (scanner, "task-run", "options-run")
    assert seen["kwargs"] == {"progress_callback": "cb-run"}


@pytest.mark.asyncio
async def test_scanner_control_start_scan_uses_live_scanner_finalize_module(monkeypatch: pytest.MonkeyPatch) -> None:
    control_module = importlib.import_module("services.dedup.services.scanner_control")
    finalize_module = importlib.import_module("services.dedup.services.scanner_finalize")
    services_package = importlib.import_module("services.dedup.services")
    seen: dict[str, Any] = {}
    marker_task = object()

    class _FakeTaskStore:
        async def create_task(self, *, scan_target: str, scan_paths: list[str]) -> Any:
            seen["create_task"] = {"scan_target": scan_target, "scan_paths": scan_paths}
            return SimpleNamespace(task_id="task-control")

    def _fake_run_scan(*call_args: Any, **call_kwargs: Any) -> Any:
        seen["run_scan_args"] = call_args
        seen["run_scan_kwargs"] = call_kwargs

        async def _dummy() -> None:
            return None

        return _dummy()

    def _fake_create_task_logged(coro: Any, *, name: str, log: Any) -> object:
        seen["task_name"] = name
        seen["task_log"] = log
        coro.close()
        return marker_task

    stale_finalize = ModuleType("services.dedup.services.scanner_finalize")

    def _stale_run_scan(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("stale alias should not be used: scanner_finalize.run_scan")

    stale_finalize.run_scan = _stale_run_scan

    options = SimpleNamespace(scan_target="all", scan_paths=["/tmp/a"])
    scanner = SimpleNamespace(
        _task_store=_FakeTaskStore(),
        _cancel_flags={},
        _pause_flags={},
        _pause_events={},
        _scan_stats={},
        _running_tasks={},
    )

    with monkeypatch.context() as scoped:
        scoped.setattr(finalize_module, "run_scan", _fake_run_scan)
        scoped.setattr(control_module.core, "create_task_logged", _fake_create_task_logged)
        scoped.setattr(services_package, "scanner_finalize", stale_finalize)

        task_id = await control_module.start_scan(scanner, options, progress_callback="cb-control")

    assert task_id == "task-control"
    assert seen["create_task"] == {"scan_target": "all", "scan_paths": ["/tmp/a"]}
    assert seen["run_scan_args"] == (scanner, "task-control", options, "cb-control")
    assert seen["run_scan_kwargs"] == {}
    assert seen["task_name"] == "dedup_scan:task-control"
    assert scanner._running_tasks == {"task-control": marker_task}


@pytest.mark.asyncio
async def test_scanner_finalize_run_scan_uses_live_collect_and_grouping_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    finalize_module = importlib.import_module("services.dedup.services.scanner_finalize")
    collect_module = importlib.import_module("services.dedup.services.scanner_collect")
    grouping_module = importlib.import_module("services.dedup.services.scanner_grouping")
    services_package = importlib.import_module("services.dedup.services")
    seen: dict[str, Any] = {}
    files = ["file-a"]
    groups = [SimpleNamespace(file_count=1, reclaimable_size=2)]

    class _FakeTaskStore:
        def __init__(self) -> None:
            self.calls: list[tuple[Any, ...]] = []

        async def start_task(self, task_id: str) -> None:
            self.calls.append(("start_task", task_id))

        async def set_results(self, task_id: str, result_groups: list[Any]) -> None:
            self.calls.append(("set_results", task_id, result_groups))

        async def complete_task(self, task_id: str, **kwargs: Any) -> None:
            self.calls.append(("complete_task", task_id, kwargs))

        async def fail_task(self, task_id: str, reason: str) -> None:
            raise AssertionError(f"fail_task should not be called: {task_id} {reason}")

        async def cancel_task(self, task_id: str) -> None:
            raise AssertionError(f"cancel_task should not be called: {task_id}")

        async def get_task(self, task_id: str) -> Any:
            return None

    async def _fake_collect_files(*call_args: Any, **call_kwargs: Any) -> tuple[list[Any], None]:
        seen["collect_args"] = call_args
        seen["collect_kwargs"] = call_kwargs
        return files, None

    async def _fake_update_incremental_state(*call_args: Any, **call_kwargs: Any) -> None:
        seen["update_args"] = call_args
        seen["update_kwargs"] = call_kwargs

    async def _fake_group_duplicates(*call_args: Any, **call_kwargs: Any) -> list[Any]:
        seen["group_args"] = call_args
        seen["group_kwargs"] = call_kwargs
        return groups

    stale_collect = ModuleType("services.dedup.services.scanner_collect")
    stale_collect.collect_files = _raise_stale_async("scanner_collect.collect_files")
    stale_collect.update_incremental_state = _raise_stale_async("scanner_collect.update_incremental_state")

    stale_grouping = ModuleType("services.dedup.services.scanner_grouping")
    stale_grouping.group_duplicates = _raise_stale_async("scanner_grouping.group_duplicates")

    scanner = SimpleNamespace(
        _task_store=_FakeTaskStore(),
        _running_tasks={"task-finalize": object()},
        _cancel_flags={},
        _pause_flags={"task-finalize": False},
        _pause_events={"task-finalize": object()},
        _scan_stats={"task-finalize": {"count": 1}},
    )
    options = SimpleNamespace(incremental=False, target="all")

    with monkeypatch.context() as scoped:
        scoped.setattr(collect_module, "collect_files", _fake_collect_files)
        scoped.setattr(collect_module, "update_incremental_state", _fake_update_incremental_state)
        scoped.setattr(grouping_module, "group_duplicates", _fake_group_duplicates)
        scoped.setattr(services_package, "scanner_collect", stale_collect)
        scoped.setattr(services_package, "scanner_grouping", stale_grouping)

        finalize_module = importlib.reload(finalize_module)
        await finalize_module.run_scan(scanner, "task-finalize", options)

    importlib.reload(finalize_module)

    assert seen["collect_args"] == (scanner, "task-finalize", options, None)
    assert seen["collect_kwargs"] == {}
    assert seen["group_args"] == (scanner, "task-finalize", files, options, None)
    assert seen["group_kwargs"] == {}
    assert seen["update_args"] == (scanner, "task-finalize", "all", files)
    assert seen["update_kwargs"] == {}
    assert scanner._task_store.calls == [
        ("start_task", "task-finalize"),
        ("set_results", "task-finalize", groups),
        (
            "complete_task",
            "task-finalize",
            {
                "duplicate_groups": 1,
                "duplicate_files": 1,
                "reclaimable_size": 2,
            },
        ),
    ]
    assert scanner._running_tasks == {}
    assert scanner._pause_flags == {}
    assert scanner._pause_events == {}
    assert scanner._scan_stats == {}
