from __future__ import annotations

import importlib
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models.clean_plan import CleanRequest as CleanPlanRequest


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


def _blocked_plan_payload(*, plan_id: str, file_id: str, warning: str, ownership: str) -> dict[str, Any]:
    return {
        "plan_id": plan_id,
        "task_id": None,
        "request": {
            "file_ids": [file_id],
            "action": "trash",
            "target_dir": None,
            "local_action": "none",
            "task_id": None,
        },
        "items": [
            {
                "file_id": file_id,
                "provenance": {
                    "data_source": "115" if ownership in {"owned", "shared_reference"} else "unknown",
                    "strm_path": None,
                    "playback_identity": None,
                    "cloud115_file_id": None,
                    "cloud115_parent_cid": None,
                    "emby_item_id": None,
                    "ownership": ownership,
                    "verified_account_identity": None,
                },
                "remote_action": "blocked",
                "local_action": "none",
                "allowed": False,
                "warnings": [warning],
                "original_path": None,
                "quarantine_path": None,
                "source_fingerprint": None,
                "size_bytes": 0,
                "status": "blocked",
            }
        ],
        "summary": {
            "total_items": 1,
            "executable_items": 0,
            "blocked_items": 1,
            "remote_items": 0,
            "local_items": 0,
            "total_bytes": 0,
        },
        "status": "planned",
        "created_at": "2026-08-16T00:00:00+00:00",
        "expires_at": "2026-08-16T00:15:00+00:00",
    }


def test_clean_single_file_uses_plan_service_contract_when_available(monkeypatch: pytest.MonkeyPatch) -> None:
    files_api = importlib.import_module("services.dedup.api.files")
    seen: dict[str, Any] = {}

    class _Plan:
        def to_dict(self) -> dict[str, Any]:
            return {
                "plan_id": "single-plan-1",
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
                            "verified_account_identity": None,
                        },
                        "remote_action": "trash",
                        "local_action": "quarantine",
                        "allowed": True,
                        "warnings": [],
                        "original_path": "/media/Movie.strm",
                        "quarantine_path": "/quarantine/single-plan-1/root-0/Movie.strm",
                        "source_fingerprint": None,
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

    monkeypatch.setattr(files_api, "get_clean_plan_service", lambda: _PlanService())
    monkeypatch.setattr(
        dedup_module,
        "get_file_ops_service",
        lambda: (_ for _ in ()).throw(AssertionError("plan service path must not use legacy FileOps.clean_file")),
    )

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/files/emby%3A9/clean",
            json={"action": "trash", "local_action": "quarantine", "task_id": " scan-1 "},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["data"]["plan_id"] == "single-plan-1"
    assert seen["request"] == CleanPlanRequest(
        file_ids=("emby:9",),
        action="trash",
        local_action="quarantine",
        task_id="scan-1",
    )


def test_clean_single_file_maps_missing_index_snapshot_to_404(monkeypatch: pytest.MonkeyPatch) -> None:
    files_api = importlib.import_module("services.dedup.api.files")

    class _PlanService:
        async def preview(self, request: CleanPlanRequest) -> Any:  # noqa: ARG002
            from services.dedup.services.clean_plan_service import CleanPlanValidationError

            raise CleanPlanValidationError("NO_SCAN_RESULT")

    monkeypatch.setattr(files_api, "get_clean_plan_service", lambda: _PlanService())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/clean", json={"action": "trash", "task_id": "scan-missing"})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "dedup.files.no_scan_result"


def test_file_detail_strips_task_id_before_index_service(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _IndexService:
        async def get_file_detail(self, task_id: Any, file_id: str) -> Any:
            seen["task_id"] = task_id
            seen["file_id"] = file_id
            return None

    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/files/file-1?task_id=%20task-1%20")

    assert response.status_code == 404
    assert seen == {"file_id": "file-1", "task_id": "task-1"}


def test_file_detail_returns_stable_load_failed_when_index_is_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    class _IndexService:
        async def get_file_detail(self, task_id: Any, file_id: str) -> Any:
            raise RuntimeError(f"result index failed: {task_id}/{file_id}")

    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/admin/api/dedup/files/file-1?task_id=task-failed")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "dedup.files.load_failed"


def test_file_recommend_strips_task_id_before_service(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _IndexService:
        async def set_recommended_file(self, task_id: Any, file_id: str) -> Any:
            seen["file_id"] = file_id
            seen["task_id"] = task_id
            return SimpleNamespace(
                file_id=file_id,
                group_id="group-1",
                old_recommended_id="old",
                new_reclaimable_size=123,
                changed=True,
            )

    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/recommend?task_id=%20task-1%20")

    assert response.status_code == 200
    assert seen == {"file_id": "file-1", "task_id": "task-1"}


def test_clean_single_file_strips_body_task_id_before_service(monkeypatch: pytest.MonkeyPatch) -> None:
    files_api = importlib.import_module("services.dedup.api.files")
    seen: dict[str, Any] = {}

    class _Plan:
        def to_dict(self) -> dict[str, Any]:
            return {
                "plan_id": "single-plan-1",
                "task_id": "task-1",
                "request": {
                    "file_ids": ["file-1"],
                    "action": "trash",
                    "target_dir": None,
                    "local_action": "none",
                    "task_id": "task-1",
                },
                "items": [],
                "summary": {
                    "total_items": 0,
                    "executable_items": 0,
                    "blocked_items": 0,
                    "remote_items": 0,
                    "local_items": 0,
                    "total_bytes": 0,
                },
                "status": "planned",
                "created_at": "2026-08-16T00:00:00+00:00",
                "expires_at": "2026-08-16T00:15:00+00:00",
            }

    class _PlanService:
        async def preview(self, request: CleanPlanRequest) -> Any:
            seen["request"] = request
            return _Plan()

    monkeypatch.setattr(files_api, "get_clean_plan_service", lambda: _PlanService())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/clean", json={"action": "trash", "task_id": " task-1 "})

    assert response.status_code == 200
    assert seen["request"] == CleanPlanRequest(
        file_ids=("file-1",),
        action="trash",
        local_action="none",
        task_id="task-1",
    )


def test_file_thumbnail_strips_task_id_before_index_service(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _IndexService:
        async def get_file_detail(self, task_id: Any, file_id: str) -> Any:
            seen["task_id"] = task_id
            seen["file_id"] = file_id
            return SimpleNamespace(thumbnail_url=None)

    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/files/file-1/thumbnail?task_id=%20task-1%20")

    assert response.status_code == 200
    assert seen == {"file_id": "file-1", "task_id": "task-1"}


@pytest.mark.parametrize(
    ("method", "path", "json_body"),
    [
        ("get", "/admin/api/dedup/files/file-1?task_id=", None),
        ("get", "/admin/api/dedup/files/file-1/thumbnail?task_id=%20%20%20", None),
        ("post", "/admin/api/dedup/files/file-1/recommend?task_id=", None),
        ("post", "/admin/api/dedup/files/file-1/clean", {"action": "trash", "task_id": ""}),
        ("post", "/admin/api/dedup/files/file-1/clean", {"action": "trash", "task_id": 123}),
    ],
)
def test_files_endpoints_reject_invalid_task_id_before_service_access(
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    json_body: dict[str, Any] | None,
) -> None:
    calls: list[str] = []

    class _FileOps:
        async def get_file_detail(self, file_id: str, task_id: Any) -> Any:  # noqa: ARG002
            calls.append("get_file_detail")
            return None

        async def set_recommended(self, file_id: str, task_id: Any) -> Any:  # noqa: ARG002
            calls.append("set_recommended")
            return SimpleNamespace(success=False, message="文件不存在")

        async def clean_file(self, file_id: str, action: str, target_dir: Any, task_id: Any) -> Any:  # noqa: ARG002
            calls.append("clean_file")
            return SimpleNamespace(success=True, file_id=file_id, action=action, released_size=0, target_path=target_dir)

    class _IndexService:
        async def get_file_detail(self, task_id: Any, file_id: str) -> Any:  # noqa: ARG002
            calls.append("index.get_file_detail")
            return None

        async def set_recommended_file(self, task_id: Any, file_id: str) -> Any:  # noqa: ARG002
            calls.append("index.set_recommended_file")
            return None

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())
    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    with _make_client() as client:
        request = getattr(client, method)
        response = request(path, json=json_body) if json_body is not None else request(path)

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.files.invalid_task_id"
    assert calls == []


def test_set_file_recommended_maps_not_found_to_404(monkeypatch: pytest.MonkeyPatch) -> None:
    class _IndexService:
        async def set_recommended_file(self, task_id: Any, file_id: str) -> Any:  # noqa: ARG002
            return None

    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _IndexService(), raising=False)

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/missing-file/recommend")

    assert response.status_code == 404
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.files.not_found"


def test_clean_single_file_returns_blocked_plan_when_file_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    files_api = importlib.import_module("services.dedup.api.files")

    class _PlanService:
        async def preview(self, request: CleanPlanRequest) -> Any:
            assert request.file_ids == ("missing-file",)
            return SimpleNamespace(
                to_dict=lambda: _blocked_plan_payload(
                    plan_id="missing-plan",
                    file_id="missing-file",
                    warning="FILE_NOT_IN_INDEX",
                    ownership="unresolved",
                )
            )

    monkeypatch.setattr(files_api, "get_clean_plan_service", lambda: _PlanService())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/missing-file/clean", json={"action": "trash"})

    assert response.status_code == 200
    item = response.json()["data"]["items"][0]
    assert item["status"] == "blocked"
    assert item["warnings"] == ["FILE_NOT_IN_INDEX"]
    assert item["provenance"]["ownership"] == "unresolved"


def test_clean_single_file_maps_invalid_action_to_stable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FileOps:
        async def clean_file(self, file_id: str, action: str, target_dir: Any, task_id: Any) -> Any:  # noqa: ARG002
            return SimpleNamespace(
                success=False,
                file_id=file_id,
                action=action,
                released_size=0,
                target_path=target_dir,
                error_message=f"无效的清理方式: {action}",
            )

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/clean", json={"action": "bad_action"})

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.files.invalid_action"


def test_clean_single_file_returns_blocked_plan_for_recommended_file(monkeypatch: pytest.MonkeyPatch) -> None:
    files_api = importlib.import_module("services.dedup.api.files")

    class _PlanService:
        async def preview(self, request: CleanPlanRequest) -> Any:
            assert request.file_ids == ("file-1",)
            return SimpleNamespace(
                to_dict=lambda: _blocked_plan_payload(
                    plan_id="recommended-plan",
                    file_id="file-1",
                    warning="RECOMMENDED_FILE_NOT_CLEANABLE",
                    ownership="owned",
                )
            )

    monkeypatch.setattr(files_api, "get_clean_plan_service", lambda: _PlanService())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/clean", json={"action": "trash"})

    assert response.status_code == 200
    item = response.json()["data"]["items"][0]
    assert item["status"] == "blocked"
    assert item["warnings"] == ["RECOMMENDED_FILE_NOT_CLEANABLE"]
    assert item["provenance"]["ownership"] == "owned"


def test_clean_single_file_blocks_unverified_remote_ownership(monkeypatch: pytest.MonkeyPatch) -> None:
    files_api = importlib.import_module("services.dedup.api.files")

    class _PlanService:
        async def preview(self, request: CleanPlanRequest) -> Any:
            assert request.file_ids == ("file-1",)
            return SimpleNamespace(
                to_dict=lambda: _blocked_plan_payload(
                    plan_id="unverified-plan",
                    file_id="file-1",
                    warning="REMOTE_OWNERSHIP_UNVERIFIED",
                    ownership="shared_reference",
                )
            )

    monkeypatch.setattr(files_api, "get_clean_plan_service", lambda: _PlanService())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/clean", json={"action": "trash"})

    assert response.status_code == 200
    item = response.json()["data"]["items"][0]
    assert item["status"] == "blocked"
    assert item["warnings"] == ["REMOTE_OWNERSHIP_UNVERIFIED"]
    assert item["provenance"]["ownership"] == "shared_reference"


def test_clean_single_file_maps_missing_move_target_dir_to_stable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FileOps:
        async def clean_file(self, file_id: str, action: str, target_dir: Any, task_id: Any) -> Any:  # noqa: ARG002
            return SimpleNamespace(
                success=False,
                file_id=file_id,
                action=action,
                released_size=0,
                target_path=target_dir,
                error_message="move 操作需要 target_dir",
            )

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/clean", json={"action": "move"})

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.files.target_dir_required"


def test_clean_single_file_maps_invalid_move_target_dir_to_stable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FileOps:
        async def clean_file(self, file_id: str, action: str, target_dir: Any, task_id: Any) -> Any:  # noqa: ARG002
            return SimpleNamespace(
                success=False,
                file_id=file_id,
                action=action,
                released_size=0,
                target_path=target_dir,
                error_message="target_dir 必须是目录 cid（整数）",
            )

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/clean", json={"action": "move", "target_dir": "bad"})

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.files.invalid_target_dir"


def test_single_file_clean_requires_json_object() -> None:
    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/emby%3A9/clean")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "dedup.files.invalid_json"
