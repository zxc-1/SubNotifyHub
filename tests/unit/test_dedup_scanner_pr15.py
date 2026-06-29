from __future__ import annotations

import asyncio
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


def test_extract_media_title_decodes_mediahelp_share_video_file_name() -> None:
    scanner_grouping = importlib.import_module("services.dedup.services.scanner_grouping")
    files = [
        SimpleNamespace(
            name="shareVideoPlayUrl?shareCode=swz6gml3fwo&fileId=2783753637317312296&fileName=%E7%BD%97%E5%B0%8F%E9%BB%91%E6%88%98%E8%AE%B0%20%282019%29%20-%201080p",
            path="https://mh.dalax.de/shareVideoPlayUrl?shareCode=swz6gml3fwo&fileName=%E7%BD%97%E5%B0%8F%E9%BB%91%E6%88%98%E8%AE%B0%20%282019%29%20-%201080p",
        )
    ]

    assert scanner_grouping.extract_media_title(None, files) == "罗小黑战记 (2019) - 1080p"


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


@pytest.mark.asyncio
async def test_get_duplicate_groups_with_task_id_falls_back_to_latest_scan_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finalize_module = importlib.import_module("services.dedup.services.scanner_finalize")
    dedup_module = importlib.import_module("services.dedup")
    history_groups = [SimpleNamespace(group_id="g-history")]

    class _TaskStore:
        async def get_latest_completed_task(self) -> None:
            return None

    class _HistoryStore:
        async def list_history(self, page: int, page_size: int, status: str | None):
            assert (page, page_size, status) == (1, 1, "completed")
            return [SimpleNamespace(task_id="history-task")], 1

        async def load(self, task_id: str):
            assert task_id == "history-task"
            return SimpleNamespace(task_id=task_id, groups=history_groups)

    scanner = SimpleNamespace(_task_store=_TaskStore())
    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: _HistoryStore())

    groups, task_id = await finalize_module.get_duplicate_groups_with_task_id(scanner)

    assert groups == history_groups
    assert task_id == "history-task"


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
async def test_scanner_control_pause_task_returns_false_when_task_store_update_returns_none() -> None:
    control_module = importlib.import_module("services.dedup.services.scanner_control")

    class _FakeTaskStore:
        async def get_task(self, task_id: str) -> Any:
            assert task_id == "task-pause"
            return SimpleNamespace(status="running")

        async def update_task(self, task_id: str, **kwargs: Any) -> None:
            assert task_id == "task-pause"
            assert kwargs == {"status": "paused"}
            return None

    scanner = SimpleNamespace(
        _task_store=_FakeTaskStore(),
        _pause_flags={},
        _pause_events={},
    )

    result = await control_module.pause_task(scanner, "task-pause")

    assert result is False


@pytest.mark.asyncio
async def test_scanner_control_resume_task_returns_false_when_task_store_update_returns_none() -> None:
    control_module = importlib.import_module("services.dedup.services.scanner_control")
    pause_event = asyncio.Event()
    pause_event.clear()

    class _FakeTaskStore:
        async def get_task(self, task_id: str) -> Any:
            assert task_id == "task-resume"
            return SimpleNamespace(status="paused")

        async def update_task(self, task_id: str, **kwargs: Any) -> None:
            assert task_id == "task-resume"
            assert kwargs == {"status": "running"}
            return None

    scanner = SimpleNamespace(
        _task_store=_FakeTaskStore(),
        _pause_flags={"task-resume": True},
        _pause_events={"task-resume": pause_event},
    )

    result = await control_module.resume_task(scanner, "task-resume")

    assert result is False
    assert scanner._pause_flags["task-resume"] is True
    assert scanner._pause_events["task-resume"].is_set() is False


@pytest.mark.asyncio
async def test_scanner_control_cancel_task_returns_false_when_task_store_cancel_returns_none() -> None:
    control_module = importlib.import_module("services.dedup.services.scanner_control")
    pause_event = asyncio.Event()
    pause_event.clear()
    fake_running_task = SimpleNamespace(done=lambda: False, cancel_called=False)

    def _cancel_running_task() -> None:
        fake_running_task.cancel_called = True

    fake_running_task.cancel = _cancel_running_task

    class _FakeTaskStore:
        async def get_task(self, task_id: str) -> Any:
            assert task_id == "task-cancel"
            return SimpleNamespace(status="running")

        async def cancel_task(self, task_id: str) -> None:
            assert task_id == "task-cancel"
            return None

    scanner = SimpleNamespace(
        _task_store=_FakeTaskStore(),
        _cancel_flags={"task-cancel": False},
        _pause_events={"task-cancel": pause_event},
        _running_tasks={"task-cancel": fake_running_task},
    )

    result = await control_module.cancel_task(scanner, "task-cancel")

    assert result is False
    assert scanner._cancel_flags["task-cancel"] is False
    assert scanner._pause_events["task-cancel"].is_set() is False
    assert fake_running_task.cancel_called is False


@pytest.mark.asyncio
async def test_scanner_finalize_run_scan_uses_live_collect_and_grouping_modules(monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: C901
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


@pytest.mark.asyncio
async def test_configured_cloud115_upstream_failure_fails_task_without_advancing_baseline(monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: C901
    finalize_module = importlib.import_module("services.dedup.services.scanner_finalize")
    grouping_module = importlib.import_module("services.dedup.services.scanner_grouping")
    source_helpers = importlib.import_module("services.dedup.services.scanner_sources")
    bootstrap_module = importlib.import_module("services.dedup.bootstrap")
    progress_module = importlib.import_module("services.dedup.services.scanner_progress")
    dedup_module = importlib.import_module("services.dedup")
    calls: list[tuple[Any, ...]] = []

    class _FakeTaskStore:
        async def start_task(self, task_id: str) -> None:
            calls.append(("start_task", task_id))

        async def update_task(self, task_id: str, **kwargs: Any) -> None:
            calls.append(("update_task", task_id, kwargs))

        async def get_task(self, task_id: str) -> Any:
            calls.append(("get_task", task_id))
            return SimpleNamespace(completed_at="2026-06-14T00:00:00Z")

        async def set_results(self, task_id: str, groups: list[Any]) -> None:
            calls.append(("set_results", task_id, groups))

        async def complete_task(self, task_id: str, **kwargs: Any) -> None:
            calls.append(("complete_task", task_id, kwargs))

        async def fail_task(self, task_id: str, reason: str) -> None:
            calls.append(("fail_task", task_id, reason))

    class _FakeIncrementalStore:
        def __init__(self) -> None:
            self.updates: list[dict[str, Any]] = []

        async def update_scan_state(self, **kwargs: Any) -> None:
            self.updates.append(kwargs)

    class _FakeHistoryStore:
        def __init__(self) -> None:
            self.saved: list[Any] = []

        async def save(self, result: Any) -> None:
            self.saved.append(result)

    async def _raise_upstream_failure(*_args: Any, **_kwargs: Any) -> int:
        raise RuntimeError("cloud115 upstream boom")

    async def _noop_check_pause(_scanner: Any, _task_id: str) -> None:
        return None

    async def _no_duplicate_groups(*_args: Any, **_kwargs: Any) -> list[Any]:
        return []

    incremental_store = _FakeIncrementalStore()
    history_store = _FakeHistoryStore()
    scanner = SimpleNamespace(
        _task_store=_FakeTaskStore(),
        _incremental_store=incremental_store,
        _running_tasks={"task-cloud-fail": object()},
        _cancel_flags={},
        _pause_flags={"task-cloud-fail": False},
        _pause_events={"task-cloud-fail": object()},
        _scan_stats={"task-cloud-fail": {"count": 1}},
    )
    options = SimpleNamespace(
        target="115",
        incremental=False,
        recursive=True,
        path_filter=None,
        scope_cid=0,
        video_only=False,
        emby_library=None,
    )

    with monkeypatch.context() as scoped:
        scoped.setattr(bootstrap_module, "get_cloud115_client", lambda: object())
        scoped.setattr(source_helpers, "_resolve_start_cid", lambda _options: 0)
        scoped.setattr(source_helpers, "_scan_115_directory", _raise_upstream_failure)
        scoped.setattr(progress_module, "check_pause", _noop_check_pause)
        scoped.setattr(grouping_module, "group_duplicates", _no_duplicate_groups)
        scoped.setattr(dedup_module, "get_scan_store", lambda: history_store)

        await finalize_module.run_scan(scanner, "task-cloud-fail", options)

    assert any(call[0] == "fail_task" and call[1] == "task-cloud-fail" and "cloud115 upstream boom" in call[2] for call in calls)
    assert not any(call[0] == "complete_task" for call in calls)
    assert not any(call[0] == "set_results" for call in calls)
    assert incremental_store.updates == []
    assert history_store.saved == []
    assert scanner._running_tasks == {}
    assert scanner._pause_flags == {}
    assert scanner._pause_events == {}
    assert scanner._scan_stats == {}


@pytest.mark.asyncio
async def test_configured_emby_upstream_http_failure_fails_task_without_advancing_baseline(monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: C901
    finalize_module = importlib.import_module("services.dedup.services.scanner_finalize")
    grouping_module = importlib.import_module("services.dedup.services.scanner_grouping")
    source_helpers = importlib.import_module("services.dedup.services.scanner_sources")
    progress_module = importlib.import_module("services.dedup.services.scanner_progress")
    dedup_module = importlib.import_module("services.dedup")
    calls: list[tuple[Any, ...]] = []

    class _FakeTaskStore:
        async def start_task(self, task_id: str) -> None:
            calls.append(("start_task", task_id))

        async def update_task(self, task_id: str, **kwargs: Any) -> None:
            calls.append(("update_task", task_id, kwargs))

        async def get_task(self, task_id: str) -> Any:
            calls.append(("get_task", task_id))
            return SimpleNamespace(completed_at="2026-06-14T00:00:00Z")

        async def set_results(self, task_id: str, groups: list[Any]) -> None:
            calls.append(("set_results", task_id, groups))

        async def complete_task(self, task_id: str, **kwargs: Any) -> None:
            calls.append(("complete_task", task_id, kwargs))

        async def fail_task(self, task_id: str, reason: str) -> None:
            calls.append(("fail_task", task_id, reason))

    class _FakeIncrementalStore:
        def __init__(self) -> None:
            self.updates: list[dict[str, Any]] = []

        async def update_scan_state(self, **kwargs: Any) -> None:
            self.updates.append(kwargs)

    class _FakeHistoryStore:
        def __init__(self) -> None:
            self.saved: list[Any] = []

        async def save(self, result: Any) -> None:
            self.saved.append(result)

    class _FakeResponse:
        status_code = 500

        def json(self) -> dict[str, Any]:
            return {}

    class _FakeHttp:
        async def get(self, _url: str, *, params: dict[str, Any], timeout: float) -> _FakeResponse:
            assert params["api_key"] == "api-key"
            assert timeout == 60.0
            return _FakeResponse()

    async def _fake_load_emby_context(_options: Any) -> tuple[Any, str, str, list[str], str | None]:
        return _FakeHttp(), "http://emby.local", "api-key", [], None

    async def _noop_check_pause(_scanner: Any, _task_id: str) -> None:
        return None

    async def _no_duplicate_groups(*_args: Any, **_kwargs: Any) -> list[Any]:
        return []

    incremental_store = _FakeIncrementalStore()
    history_store = _FakeHistoryStore()
    scanner = SimpleNamespace(
        _task_store=_FakeTaskStore(),
        _incremental_store=incremental_store,
        _running_tasks={"task-emby-fail": object()},
        _cancel_flags={},
        _pause_flags={"task-emby-fail": False},
        _pause_events={"task-emby-fail": object()},
        _scan_stats={"task-emby-fail": {"count": 1}},
    )
    options = SimpleNamespace(
        target="emby",
        incremental=False,
        recursive=True,
        path_filter=None,
        scope_cid=None,
        video_only=False,
        emby_library=None,
    )

    with monkeypatch.context() as scoped:
        scoped.setattr(source_helpers, "_load_emby_context", _fake_load_emby_context)
        scoped.setattr(progress_module, "check_pause", _noop_check_pause)
        scoped.setattr(grouping_module, "group_duplicates", _no_duplicate_groups)
        scoped.setattr(dedup_module, "get_scan_store", lambda: history_store)

        await finalize_module.run_scan(scanner, "task-emby-fail", options)

    assert any(call[0] == "fail_task" and call[1] == "task-emby-fail" and "Emby Items request failed" in call[2] for call in calls)
    assert not any(call[0] == "complete_task" for call in calls)
    assert not any(call[0] == "set_results" for call in calls)
    assert incremental_store.updates == []
    assert history_store.saved == []
    assert scanner._running_tasks == {}
    assert scanner._pause_flags == {}
    assert scanner._pause_events == {}
    assert scanner._scan_stats == {}
