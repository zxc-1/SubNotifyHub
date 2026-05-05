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


def test_clean_execute_alias_returns_error_when_execute_cleans_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Cleaner:
        async def clean_files(self, request: Any) -> CleanResult:
            assert request.file_ids == ["file-1"]
            assert request.action == "move"
            assert request.target_dir == "target"
            return CleanResult(
                success_count=0,
                failed_count=1,
                failed_files=[{"file_id": "file-1", "error": "缺少目标目录"}],
            )

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean/execute",
            json={"file_ids": ["file-1"], "action": "move", "target_dir": "target"},
        )

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.failed"
    assert "1 个文件清理失败" in payload["error"]["message"]


def test_clean_api_returns_all_skipped_when_every_file_is_protected(monkeypatch: pytest.MonkeyPatch) -> None:
    """所有目标都被白名单跳过时, 后端返回 dedup.clean.all_skipped 而不是 success.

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


def test_clean_execute_alias_returns_all_skipped_for_full_whitelist_match(monkeypatch: pytest.MonkeyPatch) -> None:
    """`/clean/execute` alias 也覆盖 ALL_SKIPPED 路径。"""

    class _Cleaner:
        async def clean_files(self, request: Any) -> CleanResult:
            assert request.file_ids == ["file-x"]
            return CleanResult(
                success_count=0,
                failed_count=0,
                skipped_count=1,
            )

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean/execute",
            json={"file_ids": ["file-x"], "action": "move"},
        )

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.all_skipped"
    assert "1 个文件被跳过" in payload["error"]["message"]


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
async def test_clean_preview_alias_uses_public_preview_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    clean_api = importlib.import_module("services.dedup.api.clean")
    dedup_module = importlib.import_module("services.dedup")
    seen: dict[str, Any] = {}

    class _Cleaner:
        async def preview_clean(self, request: Any) -> Any:
            seen["request"] = request
            real_cleaner = importlib.import_module("services.dedup.services.cleaner").Cleaner()
            return await real_cleaner.preview_clean(request)

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    result = await clean_api.clean_preview(
        _make_json_request(
            "/admin/api/dedup/clean/preview",
            {"file_ids": ["missing"], "action": "trash"},
        ),
        user="admin",
    )

    assert result["success"] is True
    assert result["data"]["dry_run"] is True
    assert result["data"]["success_count"] == 0
    assert result["data"]["failed_count"] == 0
    assert seen["request"].file_ids == ["missing"]
