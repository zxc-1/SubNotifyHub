from __future__ import annotations

import importlib
from typing import Any

import pytest


def _make_scanner():
    from services.dedup.services.scanner import MediaScanner

    return MediaScanner.__new__(MediaScanner)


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
