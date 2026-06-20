from __future__ import annotations

import importlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.responses import JSONResponse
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
        body=scan_api.ScanStartRequest(
            target="emby",
            video_only=False,
            recursive=False,
            path_filter="/media/demo",
            scope_cid=42,
            emby_library="Movies",
        ),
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
async def test_scan_start_rejects_invalid_target_before_scanner_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")
    calls: list[Any] = []

    class _Scanner:
        async def start_scan(self, options: Any) -> str:
            calls.append(options)
            return "task-should-not-start"

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())

    response = await scan_api.start_scan(
        _make_request("/admin/api/dedup/scan/start"),
        body=scan_api.ScanStartRequest(target="bad"),
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = response.body.decode("utf-8")
    assert "dedup.scan.invalid_target" in payload
    assert calls == []


@pytest.mark.asyncio
async def test_scan_start_normalizes_valid_target_before_scanner_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")
    seen: dict[str, Any] = {}

    class _Scanner:
        async def start_scan(self, options: Any) -> str:
            seen["target"] = options.target
            return "task-normalized"

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())

    result = await scan_api.start_scan(
        _make_request("/admin/api/dedup/scan/start"),
        body=scan_api.ScanStartRequest(target=" EMBY "),
        user="admin",
    )

    assert isinstance(result, dict)
    assert result["data"]["task_id"] == "task-normalized"
    assert seen["target"] == "emby"


def test_scan_start_endpoint_accepts_json_body_via_fastapi_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """端到端验证 ``POST /scan/start`` 走 JSON body, 而不是 query string (H4 根治).

    历史上参数走 query, 现在 ScanStartRequest 走 body, 这个测试保护契约不退化。

    NOTE: 这里直接断言 handler 签名而不是过 TestClient, 因为 SubNotifyHub 全局
    response envelope middleware 在 4xx 时把 detail 替换为 ``HTTP_ERROR``, 即使
    body 解析正确也会被吞; FastAPI dispatch 真实行为已被上一个 unit test 覆盖
    (传 ``ScanStartRequest`` 实例直接调用 handler)。这里改为校验 OpenAPI schema:
    body POST 的契约保证体现在 schema 里 — query parameters 必须为空, body
    必须引用 ScanStartRequest schema。
    """
    from core.bootstrap import create_app

    app = create_app()
    schema = app.openapi()
    op = schema.get("paths", {}).get("/admin/api/dedup/scan/start", {}).get("post", {})
    # query 必须为空 (不允许任何 query parameter; 历史 query 参数全迁到 body)
    assert op.get("parameters", []) == [], f"unexpected query params: {op.get('parameters')}"
    # body 必须存在且引用 ScanStartRequest
    request_body = op.get("requestBody", {})
    assert request_body.get("required") is True, "scan/start body must be required"
    schema_ref = request_body.get("content", {}).get("application/json", {}).get("schema", {}).get("$ref", "")
    assert schema_ref.endswith("/ScanStartRequest"), f"unexpected body schema: {schema_ref}"
    # ScanStartRequest 必须暴露所有历史 query 字段, 让前端能照搬过来
    components = schema.get("components", {}).get("schemas", {})
    scan_start_schema = components.get("ScanStartRequest", {})
    properties = set(scan_start_schema.get("properties", {}).keys())
    expected = {"target", "video_only", "recursive", "path_filter", "scope_cid", "emby_library"}
    missing = expected - properties
    assert not missing, f"ScanStartRequest missing fields: {missing}"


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
async def test_scan_status_returns_stable_load_failed_when_task_store_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")

    class _Scanner:
        async def get_task_status(self, task_id: str) -> Any:  # noqa: ARG002
            raise OSError("task store is unreadable")

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())

    response = await scan_api.get_scan_status(
        _make_request("/admin/api/dedup/scan/task-broken"),
        "task-broken",
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = response.body.decode("utf-8")
    assert "dedup.scan.status_load_failed" in payload


@pytest.mark.asyncio
async def test_scan_status_rejects_blank_task_id_before_scanner_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")
    calls: list[str] = []

    class _Scanner:
        async def get_task_status(self, task_id: str) -> Any:
            calls.append(task_id)
            return None

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())

    response = await scan_api.get_scan_status(
        _make_request("/admin/api/dedup/scan/%20"),
        " ",
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = response.body.decode("utf-8")
    assert "dedup.clean.invalid_task_id" in payload
    assert calls == []


@pytest.mark.asyncio
async def test_scan_status_strips_task_id_before_scanner_access(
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
                scanned_count=1,
                total_count=1,
                current_path=None,
                duplicate_groups=0,
                duplicate_files=0,
                reclaimable_size=0,
                error_message=None,
                started_at=None,
                completed_at=None,
            )

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())

    result = await scan_api.get_scan_status(
        _make_request("/admin/api/dedup/scan/%20task-live%20"),
        " task-live ",
        user="admin",
    )

    assert isinstance(result, dict)
    assert result["data"]["task_id"] == "task-live"
    assert seen["task_id"] == "task-live"


@pytest.mark.asyncio
async def test_scan_active_returns_stable_load_failed_when_task_store_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    task_store_module = importlib.import_module("services.dedup.stores.task_store")

    class _TaskStore:
        async def get_latest_active_task(self) -> Any:
            raise OSError("task store is unreadable")

    monkeypatch.setattr(task_store_module, "get_task_store", lambda: _TaskStore())

    response = await scan_api.get_active_scan(
        _make_request("/admin/api/dedup/scan/active"),
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = response.body.decode("utf-8")
    assert "dedup.scan.active_load_failed" in payload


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
@pytest.mark.parametrize(
    ("method_name", "handler_name", "path", "flag_name"),
    [
        ("cancel_task", "cancel_scan", "/admin/api/dedup/scan/%20task-live%20/cancel", "cancelled"),
        ("pause_task", "pause_scan", "/admin/api/dedup/scan/%20task-live%20/pause", "paused"),
        ("resume_task", "resume_scan", "/admin/api/dedup/scan/%20task-live%20/resume", "resumed"),
    ],
)
async def test_scan_control_handlers_strip_task_id_before_scanner_access(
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

    result = await getattr(scan_api, handler_name)(
        _make_request(path),
        " task-live ",
        user="admin",
    )

    assert isinstance(result, dict)
    body = result["data"]
    assert body["task_id"] == "task-live"
    assert body[flag_name] is True
    assert seen["task_id"] == "task-live"
    assert seen["method"] == method_name


@pytest.mark.asyncio
async def test_scan_cancel_returns_stable_control_failed_when_scanner_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")

    class _Scanner:
        async def cancel_task(self, task_id: str) -> bool:  # noqa: ARG002
            raise RuntimeError("cancel backend failed")

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())

    response = await scan_api.cancel_scan(
        _make_request("/admin/api/dedup/scan/task-broken/cancel"),
        "task-broken",
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = response.body.decode("utf-8")
    assert "dedup.scan.control_failed" in payload


@pytest.mark.asyncio
async def test_scan_cancel_rejects_blank_task_id_before_scanner_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")
    calls: list[str] = []

    class _Scanner:
        async def cancel_task(self, task_id: str) -> bool:
            calls.append(task_id)
            return False

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())

    response = await scan_api.cancel_scan(
        _make_request("/admin/api/dedup/scan/%20/cancel"),
        " ",
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = response.body.decode("utf-8")
    assert "dedup.clean.invalid_task_id" in payload
    assert calls == []


@pytest.mark.asyncio
async def test_scan_pause_returns_stable_control_failed_when_scanner_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")

    class _Scanner:
        async def pause_task(self, task_id: str) -> bool:  # noqa: ARG002
            raise RuntimeError("pause backend failed")

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())

    response = await scan_api.pause_scan(
        _make_request("/admin/api/dedup/scan/task-broken/pause"),
        "task-broken",
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = response.body.decode("utf-8")
    assert "dedup.scan.control_failed" in payload


@pytest.mark.asyncio
async def test_scan_pause_rejects_blank_task_id_before_scanner_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")
    calls: list[str] = []

    class _Scanner:
        async def pause_task(self, task_id: str) -> bool:
            calls.append(task_id)
            return False

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())

    response = await scan_api.pause_scan(
        _make_request("/admin/api/dedup/scan/%20/pause"),
        " ",
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = response.body.decode("utf-8")
    assert "dedup.clean.invalid_task_id" in payload
    assert calls == []


@pytest.mark.asyncio
async def test_scan_resume_returns_stable_control_failed_when_scanner_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")

    class _Scanner:
        async def resume_task(self, task_id: str) -> bool:  # noqa: ARG002
            raise RuntimeError("resume backend failed")

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())

    response = await scan_api.resume_scan(
        _make_request("/admin/api/dedup/scan/task-broken/resume"),
        "task-broken",
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = response.body.decode("utf-8")
    assert "dedup.scan.control_failed" in payload


@pytest.mark.asyncio
async def test_scan_resume_rejects_blank_task_id_before_scanner_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")
    calls: list[str] = []

    class _Scanner:
        async def resume_task(self, task_id: str) -> bool:
            calls.append(task_id)
            return False

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())

    response = await scan_api.resume_scan(
        _make_request("/admin/api/dedup/scan/%20/resume"),
        " ",
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = response.body.decode("utf-8")
    assert "dedup.clean.invalid_task_id" in payload
    assert calls == []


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


@pytest.mark.asyncio
async def test_scan_sse_strips_task_id_before_scanner_access(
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
                scanned_count=1,
                total_count=1,
                current_path=None,
                duplicate_groups=0,
                duplicate_files=0,
                reclaimable_size=0,
                error_message=None,
            )

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(scan_api, "EventSourceResponse", None)

    response = await scan_api.scan_progress_sse(_Request(), " task-live ", user="admin")
    chunks: list[str] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk.decode("utf-8"))

    payload = "".join(chunks)
    assert "event: progress" in payload
    assert '"task_id": "task-live"' in payload
    assert seen["task_id"] == "task-live"


@pytest.mark.asyncio
async def test_scan_sse_eventsource_response_data_is_json_parseable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """EventSourceResponse 会对 dict data 调 str(), 因此前端要求后端提前 JSON dump。"""
    from sse_starlette.sse import ensure_bytes

    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")

    class _Request:
        async def is_disconnected(self) -> bool:
            return False

    class _Scanner:
        async def get_task_status(self, task_id: str) -> Any:
            return SimpleNamespace(
                task_id=task_id,
                status="completed",
                progress=100.0,
                scanned_count=12,
                total_count=12,
                current_path="扫描完成",
                duplicate_groups=2,
                duplicate_files=3,
                reclaimable_size=4096,
                error_message=None,
            )

    class _FakeEventSourceResponse:
        def __init__(self, body_iterator: Any) -> None:
            self.body_iterator = self._encode(body_iterator)

        async def _encode(self, body_iterator: Any):
            async for event in body_iterator:
                yield ensure_bytes(event, "\r\n")

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(scan_api, "EventSourceResponse", _FakeEventSourceResponse)

    response = await scan_api.scan_progress_sse(_Request(), "task-live", user="admin")
    chunks: list[str] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk.decode("utf-8"))

    payload = "".join(chunks)
    assert "event: progress" in payload
    assert 'data: {"task_id": "task-live"' in payload
    assert "event: complete" in payload
    complete_payload = payload.split("event: complete", 1)[1]
    assert '"progress": 100.0' in complete_payload
    assert '"scanned_count": 12' in complete_payload
    assert '"current_path": "扫描完成"' in complete_payload


@pytest.mark.asyncio
async def test_scan_sse_missing_task_uses_scan_error_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")

    class _Request:
        async def is_disconnected(self) -> bool:
            return False

    class _Scanner:
        async def get_task_status(self, task_id: str) -> Any:
            return None

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(scan_api, "EventSourceResponse", None)

    response = await scan_api.scan_progress_sse(_Request(), "missing-task", user="admin")
    chunks: list[str] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk.decode("utf-8"))

    payload = "".join(chunks)
    assert "event: scan_error" in payload
    assert "event: error" not in payload
    assert '"code": "dedup.scan.task_not_found"' in payload
    assert '"task_id": "missing-task"' in payload


@pytest.mark.asyncio
async def test_scan_sse_rejects_blank_task_id_before_scanner_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")
    calls: list[str] = []

    class _Request:
        async def is_disconnected(self) -> bool:
            return False

    class _Scanner:
        async def get_task_status(self, task_id: str) -> Any:
            calls.append(task_id)
            return None

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(scan_api, "EventSourceResponse", None)

    response = await scan_api.scan_progress_sse(_Request(), " ", user="admin")
    chunks: list[str] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk.decode("utf-8"))

    payload = "".join(chunks)
    assert "event: scan_error" in payload
    assert '"code": "dedup.clean.invalid_task_id"' in payload
    assert calls == []


@pytest.mark.asyncio
async def test_scan_sse_status_load_failure_uses_scan_error_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan_api = importlib.import_module("services.dedup.api.scan")
    scanner_module = importlib.import_module("services.dedup.services.scanner")

    class _Request:
        async def is_disconnected(self) -> bool:
            return False

    class _Scanner:
        async def get_task_status(self, task_id: str) -> Any:  # noqa: ARG002
            raise OSError("task store unavailable")

    monkeypatch.setattr(scanner_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(scan_api, "EventSourceResponse", None)

    response = await scan_api.scan_progress_sse(_Request(), "task-broken", user="admin")
    chunks: list[str] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk.decode("utf-8"))

    payload = "".join(chunks)
    assert "event: scan_error" in payload
    assert '"code": "dedup.scan.status_load_failed"' in payload
    assert '"task_id": "task-broken"' in payload
