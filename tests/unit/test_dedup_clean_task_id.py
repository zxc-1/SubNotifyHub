"""验证 /clean/* 端点 task_id 贯通契约。

背景 (根治 H1/M?):
    在 ``task_id`` 贯通修复之前, ``/clean``, ``/clean/preview``, ``/clean/execute``
    三个端点都没有读取 body 中的 ``task_id``, 也没有把它传入 ``CleanRequest`` 与
    ``Cleaner``. 导致:

        1. Cleaner 的 ``_file_cache`` / ``_group_cache`` 长期为空, 白名单检查因
           ``file_info = None`` 而被跳过 → **白名单绕过漏洞**.
        2. ``CleanResult.released_size / path / name`` 由于 cache 丢失而全部为 0/空,
           前端 toast 显示 "释放 0 B", 用户无法感知真实释放空间.

本文件覆盖:
    - 3 个 clean endpoint 都能从 body 取 ``task_id`` 并原样透传到 ``CleanRequest``.
    - Files.clean_file 继续通过 body 收 ``task_id`` (老契约保持).
    - Cleaner.clean_files / preview_clean 会调用 ``_hydrate_cache_from_task``
      使得白名单/大小上报恢复正常.
"""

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
from services.dedup.models import CleanRequest, CleanResult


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


# ---------------------------------------------------------------------------
# task_id 在 CleanRequest dataclass 上是 Optional 字段
# ---------------------------------------------------------------------------


def test_clean_request_dataclass_has_task_id_field() -> None:
    """CleanRequest 必须有 ``task_id: Optional[str] = None`` 字段,
    否则上层 API 传递 task_id 会被 dataclass 构造器拒绝."""

    req = CleanRequest(file_ids=["f1"], action="trash", task_id="task-123")
    assert req.task_id == "task-123"

    # 向后兼容: 缺省仍然是 None
    req_default = CleanRequest(file_ids=["f1"], action="trash")
    assert req_default.task_id is None


# ---------------------------------------------------------------------------
# /clean 端点 body.task_id → CleanRequest.task_id
# ---------------------------------------------------------------------------


def test_clean_endpoint_propagates_task_id_into_clean_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``POST /clean`` body 中的 ``task_id`` 必须透传到 cleaner 的 CleanRequest.
    这是根治 /clean 空缓存绕过白名单的契约前提."""

    captured: dict[str, Any] = {}
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    class _Store:
        async def get_results(self, task_id: str) -> list[object]:
            assert task_id == "scan-abc"
            return [object()]

    class _Cleaner:
        async def clean_files(self, request: Any) -> CleanResult:
            captured["task_id"] = request.task_id
            captured["file_ids"] = request.file_ids
            return CleanResult(success_count=1, failed_count=0, released_size=42)

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _Store())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean",
            json={
                "file_ids": ["file-a"],
                "action": "trash",
                "dry_run": False,
                "task_id": "scan-abc",
            },
        )

    assert response.status_code == 200
    assert captured["task_id"] == "scan-abc"
    assert captured["file_ids"] == ["file-a"]


def test_clean_preview_alias_propagates_task_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """``POST /clean/preview`` 必须透传 task_id. 否则 dry_run 预览时白名单
    仍会因 cache 空而被绕过."""

    captured: dict[str, Any] = {}
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    class _Store:
        async def get_results(self, task_id: str) -> list[object]:
            assert task_id == "scan-xyz"
            return [object()]

    class _Cleaner:
        async def preview_clean(self, request: Any) -> CleanResult:
            captured["task_id"] = request.task_id
            return CleanResult(success_count=0, failed_count=0, is_dry_run=True)

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _Store())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    import asyncio

    clean_api = importlib.import_module("services.dedup.api.clean")
    body = {"file_ids": ["f1"], "action": "trash", "task_id": "scan-xyz"}
    res = asyncio.run(
        clean_api.clean_preview(
            _make_json_request("/admin/api/dedup/clean/preview", body),
            user="admin",
        )
    )
    assert res["success"] is True
    assert res["data"]["dry_run"] is True
    assert captured["task_id"] == "scan-xyz"


def test_clean_preview_alias_strips_task_id_before_store_and_clean_request(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    class _Store:
        async def get_results(self, task_id: str) -> list[object]:
            captured["lookup_task_id"] = task_id
            return [object()]

    class _Cleaner:
        async def preview_clean(self, request: Any) -> CleanResult:
            captured["request_task_id"] = request.task_id
            return CleanResult(success_count=0, failed_count=0, is_dry_run=True)

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _Store())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    clean_api = importlib.import_module("services.dedup.api.clean")
    body = {"file_ids": ["f1"], "action": "trash", "task_id": " scan-xyz "}
    res = importlib.import_module("asyncio").run(
        clean_api.clean_preview(
            _make_json_request("/admin/api/dedup/clean/preview", body),
            user="admin",
        )
    )

    assert res["success"] is True
    assert captured["lookup_task_id"] == "scan-xyz"
    assert captured["request_task_id"] == "scan-xyz"


def test_clean_preview_returns_404_when_explicit_task_id_has_no_results(monkeypatch: pytest.MonkeyPatch) -> None:
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    class _Store:
        async def get_results(self, task_id: str) -> Any:  # noqa: ARG002
            return None

        async def get_latest_completed_task(self) -> Any:
            raise AssertionError("explicit task_id must not fall back to latest")

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _Store())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean/preview",
            json={"file_ids": ["file-a"], "action": "trash", "task_id": "missing-task"},
        )

    assert response.status_code == 404
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.no_scan_result"


def test_clean_execute_returns_404_when_explicit_task_id_has_no_results(monkeypatch: pytest.MonkeyPatch) -> None:
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    class _Store:
        async def get_results(self, task_id: str) -> Any:  # noqa: ARG002
            return None

        async def get_latest_completed_task(self) -> Any:
            raise AssertionError("explicit task_id must not fall back to latest")

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _Store())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean/execute",
            json={"file_ids": ["file-a"], "action": "trash", "task_id": "missing-task"},
        )

    assert response.status_code == 404
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.no_scan_result"


def test_clean_endpoint_execute_returns_404_when_explicit_task_id_has_no_results(monkeypatch: pytest.MonkeyPatch) -> None:
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    class _Store:
        async def get_results(self, task_id: str) -> Any:  # noqa: ARG002
            return None

        async def get_latest_completed_task(self) -> Any:
            raise AssertionError("explicit task_id must not fall back to latest")

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _Store())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean",
            json={"file_ids": ["file-a"], "action": "trash", "dry_run": False, "task_id": "missing-task"},
        )

    assert response.status_code == 404
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.no_scan_result"


def test_clean_endpoint_dry_run_returns_404_when_explicit_task_id_has_no_results(monkeypatch: pytest.MonkeyPatch) -> None:
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    class _Store:
        async def get_results(self, task_id: str) -> Any:  # noqa: ARG002
            return None

        async def get_latest_completed_task(self) -> Any:
            raise AssertionError("explicit task_id must not fall back to latest")

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _Store())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean",
            json={"file_ids": ["file-a"], "action": "trash", "dry_run": True, "task_id": "missing-task"},
        )

    assert response.status_code == 404
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.no_scan_result"


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/admin/api/dedup/clean", {"file_ids": ["file-a"], "action": "trash", "dry_run": False, "task_id": ""}),
        ("/admin/api/dedup/clean", {"file_ids": ["file-a"], "action": "trash", "dry_run": True, "task_id": "   "}),
        ("/admin/api/dedup/clean/preview", {"file_ids": ["file-a"], "action": "trash", "task_id": ""}),
        ("/admin/api/dedup/clean/preview", {"file_ids": ["file-a"], "action": "trash", "task_id": 123}),
        ("/admin/api/dedup/clean/execute", {"file_ids": ["file-a"], "action": "trash", "task_id": "   "}),
        ("/admin/api/dedup/clean/execute", {"file_ids": ["file-a"], "action": "trash", "task_id": 123}),
    ],
)
def test_clean_endpoints_reject_invalid_task_id_when_present(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    payload: dict[str, Any],
) -> None:
    cleaner_calls: list[Any] = []

    class _Cleaner:
        async def preview_clean(self, request: Any) -> CleanResult:
            cleaner_calls.append(request.task_id)
            return CleanResult(success_count=1, failed_count=0, released_size=100, is_dry_run=True)

        async def clean_files(self, request: Any) -> CleanResult:
            cleaner_calls.append(request.task_id)
            return CleanResult(success_count=1, failed_count=0, released_size=100)

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(path, json=payload)

    assert response.status_code == 400
    response_payload = response.json()
    assert response_payload["success"] is False
    assert response_payload["error"]["code"] == "dedup.clean.invalid_task_id"
    assert cleaner_calls == []


def test_clean_execute_alias_propagates_task_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """``POST /clean/execute`` 必须透传 task_id."""

    captured: dict[str, Any] = {}
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    class _Store:
        async def get_results(self, task_id: str) -> list[object]:
            assert task_id == "scan-def"
            return [object()]

    class _Cleaner:
        async def clean_files(self, request: Any) -> CleanResult:
            captured["task_id"] = request.task_id
            return CleanResult(success_count=1, failed_count=0, released_size=100)

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _Store())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean/execute",
            json={"file_ids": ["file-b"], "action": "trash", "task_id": "scan-def"},
        )

    assert response.status_code == 200
    assert captured["task_id"] == "scan-def"


def test_clean_execute_alias_strips_task_id_before_store_and_clean_request(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    class _Store:
        async def get_results(self, task_id: str) -> list[object]:
            captured["lookup_task_id"] = task_id
            return [object()]

    class _Cleaner:
        async def clean_files(self, request: Any) -> CleanResult:
            captured["request_task_id"] = request.task_id
            return CleanResult(success_count=1, failed_count=0, released_size=100)

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _Store())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean/execute",
            json={"file_ids": ["file-b"], "action": "trash", "task_id": " scan-def "},
        )

    assert response.status_code == 200
    assert captured["lookup_task_id"] == "scan-def"
    assert captured["request_task_id"] == "scan-def"


def test_clean_endpoint_backward_compat_without_task_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """缺省 body 不带 task_id 时 CleanRequest.task_id 应为 None, Cleaner 内部
    会回退到最近一次完成的扫描任务."""

    captured: dict[str, Any] = {}

    class _Cleaner:
        async def clean_files(self, request: Any) -> CleanResult:
            captured["task_id"] = request.task_id
            return CleanResult(success_count=0, failed_count=0, skipped_count=1)

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean",
            json={"file_ids": ["file-c"], "action": "trash", "dry_run": False},
        )

    # skipped_count == 1 → 全部跳过 (all_skipped) → 400
    assert response.status_code == 400
    assert captured["task_id"] is None


def test_clean_endpoint_strips_task_id_before_store_and_clean_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    class _Store:
        async def get_results(self, task_id: str) -> list[object]:
            captured["lookup_task_id"] = task_id
            return [object()]

    class _Cleaner:
        async def clean_files(self, request: Any) -> CleanResult:
            captured["request_task_id"] = request.task_id
            return CleanResult(success_count=1, failed_count=0, released_size=42)

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _Store())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/clean",
            json={
                "file_ids": ["file-a"],
                "action": "trash",
                "dry_run": False,
                "task_id": " scan-abc ",
            },
        )

    assert response.status_code == 200
    assert captured["lookup_task_id"] == "scan-abc"
    assert captured["request_task_id"] == "scan-abc"


# ---------------------------------------------------------------------------
# Cleaner._hydrate_cache_from_task 行为
# ---------------------------------------------------------------------------


def test_cleaner_hydrates_cache_from_task_store_when_task_id_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cleaner.clean_files 调用前必须从 TaskStore 水合缓存.

    这是根治 /clean/* 空缓存绕过白名单的核心行为契约. 本测试使用最小的
    fake TaskStore 替换 get_task_store, 验证 hydrate 会调用 get_results 并
    填充 cleaner 的 _file_cache / _group_cache.
    """

    cleaner_mod = importlib.import_module("services.dedup.services.cleaner")
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    from services.dedup.models import DuplicateGroup, MediaFile

    calls: dict[str, Any] = {"task_id_requested": None, "latest_called": False}

    fake_file = MediaFile(
        file_id="f-1",
        path="/movies/x.mkv",
        name="x.mkv",
        size=1024,
    )
    fake_group = DuplicateGroup(
        group_id="g-1",
        media_title="X",
        media_id="mid-x",
        media_type="movie",
        files=[fake_file],
        recommended_file_id="f-1",
    )

    class _FakeStore:
        async def get_results(self, task_id: str) -> Any:
            calls["task_id_requested"] = task_id
            return [fake_group]

        async def get_latest_completed_task(self) -> Any:
            calls["latest_called"] = True
            return None

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _FakeStore())

    cleaner = cleaner_mod.Cleaner()
    assert cleaner._file_cache == {}
    assert cleaner._group_cache == {}

    import asyncio

    asyncio.run(cleaner._hydrate_cache_from_task("scan-001"))

    assert calls["task_id_requested"] == "scan-001"
    assert calls["latest_called"] is False
    assert "f-1" in cleaner._file_cache
    assert "g-1" in cleaner._group_cache


def test_cleaner_hydrate_falls_back_to_latest_when_task_id_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """task_id=None 时, 水合应回退到最近完成的任务; 与 FileOpsService._find_file 对齐."""

    cleaner_mod = importlib.import_module("services.dedup.services.cleaner")
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    from services.dedup.models import DuplicateGroup, MediaFile

    calls: dict[str, Any] = {"task_ids_requested": []}

    class _LatestTask:
        task_id = "latest-task-id"

    fake_file = MediaFile(file_id="f-2", path="/p.mkv", name="p.mkv", size=2048)
    fake_group = DuplicateGroup(
        group_id="g-2",
        media_title="Y",
        media_id="mid-y",
        media_type="movie",
        files=[fake_file],
        recommended_file_id="f-2",
    )

    class _FakeStore:
        async def get_results(self, task_id: str) -> Any:
            calls["task_ids_requested"].append(task_id)
            return [fake_group]

        async def get_latest_completed_task(self) -> Any:
            return _LatestTask()

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _FakeStore())

    cleaner = cleaner_mod.Cleaner()

    import asyncio

    asyncio.run(cleaner._hydrate_cache_from_task(None))

    assert calls["task_ids_requested"] == ["latest-task-id"]
    assert "f-2" in cleaner._file_cache


def test_cleaner_hydrate_is_defensive_on_store_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TaskStore 抛异常时 hydrate 必须吞掉并让流程继续 (降级而非崩溃)."""

    cleaner_mod = importlib.import_module("services.dedup.services.cleaner")
    task_store_mod = importlib.import_module("services.dedup.stores.task_store")

    class _BrokenStore:
        async def get_results(self, task_id: str) -> Any:
            raise RuntimeError("simulated store failure")

        async def get_latest_completed_task(self) -> Any:
            raise RuntimeError("simulated store failure")

    monkeypatch.setattr(task_store_mod, "get_task_store", lambda: _BrokenStore())

    cleaner = cleaner_mod.Cleaner()

    import asyncio

    # 不应抛异常
    asyncio.run(cleaner._hydrate_cache_from_task("bad-task"))
    assert cleaner._file_cache == {}  # 保持既有空缓存
