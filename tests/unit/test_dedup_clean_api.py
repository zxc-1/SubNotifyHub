from __future__ import annotations

import importlib
import json
from typing import Any

import pytest
from fastapi import Request as FastAPIRequest
from fastapi.testclient import TestClient
from starlette.requests import Request

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models import CleanResult
from services.dedup.models.clean_plan import CleanRequest as CleanPlanRequest
from services.dedup.services.errors import OperationLogPersistenceError


def _make_json_request(path: str, body: dict[str, Any]) -> Request:
    async def _receive() -> dict[str, Any]:
        return {
            "type": "http.request",
            "body": json.dumps(body).encode("utf-8"),
            "more_body": False,
        }

    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("utf-8"),
            "query_string": b"",
            "headers": [(b"content-type", b"application/json")],
            "client": ("127.0.0.1", 0),
            "server": ("testserver", 80),
        },
        receive=_receive,
    )


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: FastAPIRequest) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


@pytest.mark.asyncio
async def test_clean_dry_run_uses_public_preview_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    clean_api = importlib.import_module("services.dedup.api.clean")
    dedup_module = importlib.import_module("services.dedup")
    seen: dict[str, Any] = {}

    class _Cleaner:
        async def preview_clean(self, request: Any) -> Any:
            seen["request"] = request
            real_cleaner = importlib.import_module("services.dedup.services.cleaner").Cleaner()
            return await real_cleaner.preview_clean(request)

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    result = await clean_api.clean_files(
        _make_json_request(
            "/admin/api/dedup/clean",
            {"file_ids": ["missing"], "action": "trash", "dry_run": True},
        ),
        user="admin",
    )

    assert result["success"] is True
    assert result["data"]["dry_run"] is True
    assert result["data"]["success_count"] == 0
    assert result["data"]["failed_count"] == 0
    assert seen["request"].file_ids == ["missing"]


@pytest.mark.asyncio
async def test_clean_api_parses_string_false_dry_run_as_execute(monkeypatch: pytest.MonkeyPatch) -> None:
    clean_api = importlib.import_module("services.dedup.api.clean")
    calls: list[str] = []

    class _Cleaner:
        async def preview_clean(self, request: Any) -> CleanResult:  # noqa: ARG002
            calls.append("preview")
            return CleanResult(success_count=0, failed_count=0, is_dry_run=True)

        async def clean_files(self, request: Any) -> CleanResult:
            calls.append("clean")
            assert request.file_ids == ["file-1"]
            assert request.action == "trash"
            return CleanResult(success_count=1, failed_count=0, released_size=1024)

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    result = await clean_api.clean_files(
        _make_json_request(
            "/admin/api/dedup/clean",
            {"file_ids": ["file-1"], "action": "trash", "dry_run": "false"},
        ),
        user="admin",
    )

    assert result["success"] is True
    assert result["data"]["dry_run"] is False
    assert result["data"]["success_count"] == 1
    assert calls == ["clean"]


def test_clean_api_rejects_unrecognized_dry_run_string_without_executing(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Cleaner:
        async def preview_clean(self, request: Any) -> Any:  # noqa: ARG002
            raise AssertionError("invalid dry_run must not reach preview")

        async def clean_files(self, request: Any) -> Any:  # noqa: ARG002
            raise AssertionError("invalid dry_run must not execute clean")

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean",
            json={"file_ids": ["f1"], "action": "trash", "dry_run": "oops"},
        )

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["code"] == "dedup.clean.invalid_dry_run"


def test_clean_api_rejects_blank_dry_run_string_without_executing(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class _Cleaner:
        async def preview_clean(self, request: Any) -> CleanResult:  # noqa: ARG002
            calls.append("preview")
            return CleanResult(success_count=0, failed_count=0, is_dry_run=True)

        async def clean_files(self, request: Any) -> CleanResult:  # noqa: ARG002
            calls.append("clean")
            return CleanResult(success_count=1, failed_count=0, released_size=1024)

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean",
            json={"file_ids": ["f1"], "action": "trash", "dry_run": ""},
        )

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["code"] == "dedup.clean.invalid_dry_run"
    assert calls == []


@pytest.mark.parametrize(
    "path",
    [
        "/admin/api/dedup/clean",
        "/admin/api/dedup/clean/preview",
    ],
)
def test_clean_endpoints_require_explicit_action(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    calls: list[str] = []

    class _Cleaner:
        async def preview_clean(self, request: Any) -> CleanResult:  # noqa: ARG002
            calls.append("preview")
            return CleanResult(success_count=0, failed_count=0, is_dry_run=True)

        async def clean_files(self, request: Any) -> CleanResult:  # noqa: ARG002
            calls.append("clean")
            return CleanResult(success_count=1, failed_count=0, released_size=1024)

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(path, json={"file_ids": ["f1"], "dry_run": False})

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["code"] == "dedup.clean.missing_action"
    assert calls == []


@pytest.mark.parametrize(
    "path",
    [
        "/admin/api/dedup/clean",
        "/admin/api/dedup/clean/preview",
    ],
)
@pytest.mark.parametrize("file_ids", ["abc", [123], ["   "]])
def test_clean_endpoints_reject_invalid_file_ids(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    file_ids: Any,
) -> None:
    class _Cleaner:
        async def preview_clean(self, request: Any) -> Any:  # noqa: ARG002
            raise AssertionError("invalid file_ids must not reach cleaner")

        async def clean_files(self, request: Any) -> Any:  # noqa: ARG002
            raise AssertionError("invalid file_ids must not reach cleaner")

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(path, json={"file_ids": file_ids, "action": "trash"})

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["code"] == "dedup.clean.invalid_file_ids"


def test_clean_api_returns_error_when_execute_cleans_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Cleaner:
        async def clean_files(self, request: Any) -> CleanResult:
            assert request.file_ids == ["file-1", "file-2"]
            assert request.action == "trash"
            return CleanResult(
                success_count=0,
                failed_count=2,
                failed_files=[
                    {"file_id": "file-1", "error": "缺少 115 操作客户端"},
                    {"file_id": "file-2", "error": "缺少 115 操作客户端"},
                ],
            )

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean",
            json={"file_ids": ["file-1", "file-2"], "action": "trash", "dry_run": False},
        )

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.failed"
    assert "2 个文件清理失败" in payload["error"]["message"]


def test_clean_api_returns_stable_error_when_operation_log_write_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Cleaner:
        async def clean_files(self, request: Any) -> CleanResult:  # noqa: ARG002
            raise OperationLogPersistenceError("operation log was not persisted")

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean",
            json={"file_ids": ["file-1"], "action": "trash", "dry_run": False},
        )

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.operation_log_failed"
    assert "操作日志未保存" in payload["error"]["message"]


@pytest.mark.parametrize(
    "path",
    [
        "/admin/api/dedup/clean",
        "/admin/api/dedup/clean/preview",
    ],
)
def test_clean_endpoints_reject_non_numeric_move_target_dir(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    class _Cleaner:
        async def preview_clean(self, request: Any) -> Any:  # noqa: ARG002
            raise AssertionError("invalid target_dir must not reach preview")

        async def clean_files(self, request: Any) -> Any:  # noqa: ARG002
            raise AssertionError("invalid target_dir must not reach cleaner")

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(path, json={"file_ids": ["file-1"], "action": "move", "target_dir": "abc"})

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.invalid_target_dir"


def test_clean_api_returns_all_skipped_when_every_file_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    """所有目标都被跳过时, 后端返回 dedup.clean.all_skipped 而不是 success.

    根治 M7: groupDrawer 不再做 preview-then-execute 双调用,
    依赖后端在 ALL_SKIPPED 场景返回 4xx 让前端 catch (err) 显示原因。
    """

    class _Cleaner:
        async def clean_files(self, request: Any) -> CleanResult:
            assert request.file_ids == ["file-a", "file-b"]
            return CleanResult(
                success_count=0,
                failed_count=0,
                skipped_count=2,
            )

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean",
            json={"file_ids": ["file-a", "file-b"], "action": "move", "dry_run": False},
        )

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.all_skipped"
    assert "2 个文件被跳过" in payload["error"]["message"]


def test_clean_api_exposes_skipped_count_in_success_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    """成功 payload 必须包含 skipped_count, 让前端能展示"成功 X · 失败 Y · 跳过 Z"。"""

    class _Cleaner:
        async def clean_files(self, request: Any) -> CleanResult:
            return CleanResult(
                success_count=1,
                failed_count=0,
                skipped_count=1,
                released_size=4096,
            )

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean",
            json={"file_ids": ["file-1", "file-2"], "action": "move", "dry_run": False},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["success_count"] == 1
    assert payload["data"]["failed_count"] == 0
    assert payload["data"]["skipped_count"] == 1
    assert payload["data"]["released_size"] == 4096


@pytest.mark.asyncio
async def test_clean_preview_alias_returns_persisted_plan_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    clean_api = importlib.import_module("services.dedup.api.clean")
    dedup_module = importlib.import_module("services.dedup")
    seen: dict[str, Any] = {}

    class _Plan:
        def to_dict(self) -> dict[str, Any]:
            return {
                "plan_id": "plan-preview-1",
                "task_id": "scan-1",
                "request": {
                    "file_ids": ["emby:9"],
                    "action": "trash",
                    "target_dir": None,
                    "local_action": "quarantine",
                    "task_id": "scan-1",
                },
                "items": [
                    {
                        "file_id": "emby:9",
                        "provenance": {
                            "data_source": "emby",
                            "strm_path": "/media/Movie.strm",
                            "playback_identity": "account-a:42",
                            "cloud115_file_id": "42",
                            "cloud115_parent_cid": 7,
                            "emby_item_id": "9",
                            "ownership": "owned",
                        },
                        "remote_action": "trash",
                        "local_action": "quarantine",
                        "allowed": True,
                        "warnings": [],
                        "original_path": "/media/Movie.strm",
                        "quarantine_path": "/quarantine/plan-preview-1/root-0/Movie.strm",
                        "source_fingerprint": {
                            "device": 1,
                            "inode": 2,
                            "size": 3,
                            "mtime_ns": 4,
                        },
                        "size_bytes": 3,
                        "status": "planned",
                    }
                ],
                "summary": {
                    "total_items": 1,
                    "executable_items": 1,
                    "blocked_items": 0,
                    "remote_items": 1,
                    "local_items": 1,
                    "total_bytes": 3,
                },
                "status": "planned",
                "created_at": "2026-08-16T00:00:00+00:00",
                "expires_at": "2026-08-16T00:15:00+00:00",
            }

    class _PlanService:
        async def preview(self, request: CleanPlanRequest) -> Any:
            seen["request"] = request
            return _Plan()

    class _LegacyCleaner:
        async def preview_clean(self, request: Any) -> Any:  # noqa: ARG002
            raise AssertionError("/clean/preview must use CleanPlanService.preview")

    class _TaskStore:
        async def get_results(self, task_id: str) -> list[object]:
            assert task_id == "scan-1"
            return [object()]

    monkeypatch.setattr(clean_api, "get_clean_plan_service", lambda: _PlanService())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _LegacyCleaner())
    monkeypatch.setattr(importlib.import_module("services.dedup.stores.task_store"), "get_task_store", lambda: _TaskStore())

    result = await clean_api.clean_preview(
        _make_json_request(
            "/admin/api/dedup/clean/preview",
            {
                "file_ids": ["emby:9"],
                "action": "trash",
                "local_action": "quarantine",
                "task_id": "scan-1",
            },
        ),
        user="admin",
    )

    assert result["success"] is True
    assert result["data"]["plan_id"] == "plan-preview-1"
    assert result["data"]["summary"]["total_items"] == 1
    assert result["data"]["items"][0]["file_id"] == "emby:9"
    assert seen["request"] == CleanPlanRequest(
        file_ids=("emby:9",),
        action="trash",
        local_action="quarantine",
        task_id="scan-1",
    )


def test_clean_preview_requires_plan_service_without_legacy_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    clean_api = importlib.import_module("services.dedup.api.clean")
    dedup_module = importlib.import_module("services.dedup")

    class _LegacyCleaner:
        async def preview_clean(self, request: Any) -> Any:  # noqa: ARG002
            raise AssertionError("/clean/preview must not fall back to legacy Cleaner.preview_clean")

    monkeypatch.setattr(clean_api, "get_clean_plan_service", lambda: None)
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _LegacyCleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean/preview",
            json={"file_ids": ["emby:9"], "action": "trash"},
        )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dedup.clean.plan_service_unavailable"


def test_preview_plan_id_can_be_executed_without_recomputing_request(monkeypatch: pytest.MonkeyPatch) -> None:
    clean_api = importlib.import_module("services.dedup.api.clean")
    clean_executor = importlib.import_module("services.dedup.services.clean_executor")
    dedup_module = importlib.import_module("services.dedup")
    executed: list[str] = []

    class _Plan:
        def to_dict(self) -> dict[str, Any]:
            return {
                "plan_id": "plan-preview-1",
                "task_id": "scan-1",
                "request": {
                    "file_ids": ["emby:9"],
                    "action": "trash",
                    "target_dir": None,
                    "local_action": "quarantine",
                    "task_id": "scan-1",
                },
                "items": [
                    {
                        "file_id": "emby:9",
                        "provenance": {
                            "data_source": "emby",
                            "strm_path": "/media/Movie.strm",
                            "playback_identity": "account-a:42",
                            "cloud115_file_id": "42",
                            "cloud115_parent_cid": 7,
                            "emby_item_id": "9",
                            "ownership": "owned",
                        },
                        "remote_action": "trash",
                        "local_action": "quarantine",
                        "allowed": True,
                        "warnings": [],
                        "original_path": "/media/Movie.strm",
                        "quarantine_path": "/quarantine/plan-preview-1/root-0/Movie.strm",
                        "source_fingerprint": {
                            "device": 1,
                            "inode": 2,
                            "size": 3,
                            "mtime_ns": 4,
                        },
                        "size_bytes": 3,
                        "status": "planned",
                    }
                ],
                "summary": {
                    "total_items": 1,
                    "executable_items": 1,
                    "blocked_items": 0,
                    "remote_items": 1,
                    "local_items": 1,
                    "total_bytes": 3,
                },
                "status": "planned",
                "created_at": "2026-08-16T00:00:00+00:00",
                "expires_at": "2026-08-16T00:15:00+00:00",
            }

    class _PlanService:
        async def preview(self, request: CleanPlanRequest) -> Any:
            return _Plan()

    class SimpleExecutionResult:
        def __init__(self, plan_id: str) -> None:
            self.plan_id = plan_id

        def to_dict(self) -> dict[str, Any]:
            return {
                "plan_id": self.plan_id,
                "status": "completed",
                "items": [],
                "success_count": 1,
                "failed_count": 0,
            }

    class _Executor:
        async def execute(self, plan_id: str) -> Any:
            executed.append(plan_id)
            return SimpleExecutionResult(plan_id)

    monkeypatch.setattr(clean_api, "get_clean_plan_service", lambda: _PlanService())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: (_ for _ in ()).throw(AssertionError("legacy cleaner must not run")))
    clean_executor.set_clean_executor(_Executor())
    try:
        with _make_client() as client:
            preview_response = client.post(
                "/admin/api/dedup/clean/preview",
                json={"file_ids": ["emby:9"], "action": "trash"},
            )
            plan_id = preview_response.json()["data"]["plan_id"]
            execute_response = client.post("/admin/api/dedup/clean/execute", json={"plan_id": plan_id})
    finally:
        clean_executor.set_clean_executor(None)

    assert preview_response.status_code == 200
    assert execute_response.status_code == 200
    assert executed == ["plan-preview-1"]
    assert execute_response.json()["data"]["plan_id"] == "plan-preview-1"


def test_execute_requires_plan_id() -> None:
    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean/execute",
            json={"file_ids": ["115-1"], "action": "trash"},
        )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "dedup.clean.plan_required"


def test_clean_preview_rejects_invalid_action_with_stable_code() -> None:
    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean/preview",
            json={"file_ids": ["115-1"], "action": "delete"},
        )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "dedup.clean.invalid_action"
