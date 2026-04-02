from __future__ import annotations

import importlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.requests import Request

import services.dedup as dedup_module

ROOT = Path(__file__).resolve().parents[2]
SCAN_API_PATH = ROOT / "services/dedup/api/scan.py"


def _raise_stale(name: str):
    def _raiser(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError(f"stale export should not be used: {name}")

    return _raiser


def test_scan_api_source_does_not_import_root_dedup_exports() -> None:
    text = SCAN_API_PATH.read_text(encoding="utf-8")

    assert "from services.dedup import" not in text


def _make_request(path: str) -> Request:
    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("utf-8"),
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 0),
            "server": ("testserver", 80),
        }
    )


@pytest.mark.asyncio
async def test_scan_start_uses_live_canonical_modules_when_root_exports_are_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scan_models = importlib.import_module("services.dedup.models.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")
    seen: dict[str, Any] = {}

    class _LiveOptions:
        def __init__(self, **kwargs: Any) -> None:
            seen["options_kwargs"] = kwargs
            for key, value in kwargs.items():
                setattr(self, key, value)

    class _Scanner:
        async def start_scan(self, options: Any) -> str:
            seen["options_object"] = options
            return "task-live"

    monkeypatch.setattr(scan_models, "ScanOptions", _LiveOptions)
    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(dedup_module, "ScanOptions", _raise_stale("services.dedup.ScanOptions"))
    monkeypatch.setattr(dedup_module, "get_media_scanner", _raise_stale("services.dedup.get_media_scanner"))

    result = await scan_api.start_scan(
        _make_request("/admin/api/dedup/scan/start"),
        target="emby",
        video_only=False,
        recursive=False,
        path_filter="/media/demo",
        scope_cid=42,
        emby_library="Movies",
        user="admin",
    )

    assert isinstance(result, dict)
    body = result["data"]
    assert body["task_id"] == "task-live"
    assert seen["options_object"].target == "emby"
    assert seen["options_kwargs"] == {
        "target": "emby",
        "video_only": False,
        "recursive": False,
        "path_filter": "/media/demo",
        "scope_cid": 42,
        "emby_library": "Movies",
    }


@pytest.mark.asyncio
async def test_scan_status_uses_live_scanner_getter_when_root_export_is_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")
    seen: dict[str, Any] = {}

    class _Scanner:
        async def get_task_status(self, task_id: str) -> Any:
            seen["task_id"] = task_id
            return SimpleNamespace(
                task_id=task_id,
                status="completed",
                progress=100.0,
                scanned_count=12,
                total_count=12,
                current_path="/media/demo/file.mkv",
                duplicate_groups=2,
                duplicate_files=3,
                reclaimable_size=4096,
                error_message=None,
                started_at="2026-04-03T00:00:00+00:00",
                completed_at="2026-04-03T00:05:00+00:00",
            )

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(dedup_module, "get_media_scanner", _raise_stale("services.dedup.get_media_scanner"))

    result = await scan_api.get_scan_status(
        _make_request("/admin/api/dedup/scan/task-live"),
        "task-live",
        user="admin",
    )

    assert isinstance(result, dict)
    body = result["data"]
    assert body["task_id"] == "task-live"
    assert body["status"] == "completed"
    assert body["progress"] == 100.0
    assert seen["task_id"] == "task-live"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method_name", "handler_name", "path", "flag_name"),
    [
        ("cancel_task", "cancel_scan", "/admin/api/dedup/scan/task-live/cancel", "cancelled"),
        ("pause_task", "pause_scan", "/admin/api/dedup/scan/task-live/pause", "paused"),
        ("resume_task", "resume_scan", "/admin/api/dedup/scan/task-live/resume", "resumed"),
    ],
)
async def test_scan_control_handlers_use_live_scanner_getter_when_root_export_is_stale(
    monkeypatch: pytest.MonkeyPatch,
    method_name: str,
    handler_name: str,
    path: str,
    flag_name: str,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")
    seen: dict[str, Any] = {}

    class _Scanner:
        async def cancel_task(self, task_id: str) -> bool:
            seen["task_id"] = task_id
            seen["method"] = "cancel_task"
            return True

        async def pause_task(self, task_id: str) -> bool:
            seen["task_id"] = task_id
            seen["method"] = "pause_task"
            return True

        async def resume_task(self, task_id: str) -> bool:
            seen["task_id"] = task_id
            seen["method"] = "resume_task"
            return True

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(dedup_module, "get_media_scanner", _raise_stale("services.dedup.get_media_scanner"))

    result = await getattr(scan_api, handler_name)(
        _make_request(path),
        "task-live",
        user="admin",
    )

    assert isinstance(result, dict)
    body = result["data"]
    assert body["task_id"] == "task-live"
    assert body[flag_name] is True
    assert seen["task_id"] == "task-live"
    assert seen["method"] == method_name


@pytest.mark.asyncio
async def test_scan_sse_uses_live_scanner_getter_when_root_export_is_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")
    seen: dict[str, Any] = {}

    class _Request:
        async def is_disconnected(self) -> bool:
            return False

    class _Scanner:
        async def get_task_status(self, task_id: str) -> Any:
            seen["task_id"] = task_id
            return SimpleNamespace(
                task_id=task_id,
                status="completed",
                progress=100.0,
                scanned_count=12,
                total_count=12,
                current_path="/media/demo/file.mkv",
                duplicate_groups=2,
                duplicate_files=3,
                reclaimable_size=4096,
                error_message=None,
            )

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(dedup_module, "get_media_scanner", _raise_stale("services.dedup.get_media_scanner"))
    monkeypatch.setattr(scan_api, "EventSourceResponse", None)

    response = await scan_api.scan_progress_sse(_Request(), "task-live", user="admin")
    chunks: list[str] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk.decode("utf-8"))

    payload = "".join(chunks)
    assert "event: progress" in payload
    assert '"task_id": "task-live"' in payload
    assert "event: complete" in payload
    assert seen["task_id"] == "task-live"
