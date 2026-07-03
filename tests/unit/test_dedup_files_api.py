from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


def test_file_detail_strips_task_id_before_service(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _FileOps:
        async def get_file_detail(self, file_id: str, task_id: Any) -> Any:
            seen["file_id"] = file_id
            seen["task_id"] = task_id
            return None

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/files/file-1?task_id=%20task-1%20")

    assert response.status_code == 404
    assert seen == {"file_id": "file-1", "task_id": "task-1"}


def test_file_recommend_strips_task_id_before_service(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _FileOps:
        async def set_recommended(self, file_id: str, task_id: Any) -> Any:
            seen["file_id"] = file_id
            seen["task_id"] = task_id
            return SimpleNamespace(
                success=True,
                file_id=file_id,
                group_id="group-1",
                old_recommended_id="old",
                new_reclaimable_size=123,
                message="ok",
            )

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/recommend?task_id=%20task-1%20")

    assert response.status_code == 200
    assert seen == {"file_id": "file-1", "task_id": "task-1"}


def test_clean_single_file_strips_body_task_id_before_service(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _FileOps:
        async def clean_file(self, file_id: str, action: str, target_dir: Any, task_id: Any) -> Any:
            seen["file_id"] = file_id
            seen["action"] = action
            seen["target_dir"] = target_dir
            seen["task_id"] = task_id
            return SimpleNamespace(success=True, file_id=file_id, action=action, released_size=0, target_path=target_dir)

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/clean", json={"action": "trash", "task_id": " task-1 "})

    assert response.status_code == 200
    assert seen["task_id"] == "task-1"


def test_file_thumbnail_strips_task_id_before_service(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _FileOps:
        async def get_file_detail(self, file_id: str, task_id: Any) -> Any:
            seen["file_id"] = file_id
            seen["task_id"] = task_id
            return SimpleNamespace(thumbnail_url=None)

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())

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

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())

    with _make_client() as client:
        request = getattr(client, method)
        response = request(path, json=json_body) if json_body is not None else request(path)

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.files.invalid_task_id"
    assert calls == []


def test_set_file_recommended_maps_not_found_to_404(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FileOps:
        async def set_recommended(self, file_id: str, task_id: Any) -> Any:  # noqa: ARG002
            return SimpleNamespace(success=False, file_id=file_id, group_id="", message="文件不存在")

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/missing-file/recommend")

    assert response.status_code == 404
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.files.not_found"


def test_clean_single_file_maps_not_found_to_404(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FileOps:
        async def clean_file(self, file_id: str, action: str, target_dir: Any, task_id: Any) -> Any:  # noqa: ARG002
            return SimpleNamespace(
                success=False,
                file_id=file_id,
                action=action,
                released_size=0,
                target_path=target_dir,
                error_message="文件不存在",
            )

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/missing-file/clean", json={"action": "trash"})

    assert response.status_code == 404
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.files.not_found"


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


def test_clean_single_file_maps_recommended_file_to_stable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FileOps:
        async def clean_file(self, file_id: str, action: str, target_dir: Any, task_id: Any) -> Any:  # noqa: ARG002
            return SimpleNamespace(
                success=False,
                file_id=file_id,
                action=action,
                released_size=0,
                target_path=target_dir,
                error_message="不能清理推荐保留版本",
            )

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/clean", json={"action": "trash"})

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.files.recommended_not_cleanable"


def test_clean_single_file_maps_cloud115_unavailable_to_service_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FileOps:
        async def clean_file(self, file_id: str, action: str, target_dir: Any, task_id: Any) -> Any:  # noqa: ARG002
            return SimpleNamespace(
                success=False,
                file_id=file_id,
                action=action,
                released_size=0,
                target_path=target_dir,
                error_message="Cloud115 文件操作客户端不可用",
            )

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/clean", json={"action": "trash"})

    assert response.status_code == 503
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.files.cloud115_unavailable"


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
