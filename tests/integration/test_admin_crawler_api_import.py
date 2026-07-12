from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from admin import routes_crawler_api as crawler_api
from admin.routes_base import get_admin_user
from core.bootstrap import create_app


class ImportStubUsecase:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.returns: dict[str, Any] = {}

    def _set(self, name: str, value: Any) -> None:
        self.returns[name] = value

    def _record(self, name: str, **kwargs: Any) -> Any:
        self.calls.append((name, kwargs))
        return self.returns.get(name, {"ok": True, "data": {}, "meta": {}, "error": None})

    async def import_preview(self, upload_file: Any) -> Any:
        return self._record("import_preview", filename=upload_file.filename)

    async def import_apply(self, *, import_id: str, confirm: bool) -> Any:
        return self._record("import_apply", import_id=import_id, confirm=confirm)

    async def import_job_status(self, *, job_id: str) -> Any:
        return self._record("import_job_status", job_id=job_id)

    async def import_active_job(self) -> Any:
        return self._record("import_active_job")


@pytest.fixture()
def stub_uc(monkeypatch: pytest.MonkeyPatch) -> ImportStubUsecase:
    stub = ImportStubUsecase()
    monkeypatch.setattr(crawler_api, "_uc", lambda _request: stub)
    return stub


@pytest.fixture()
def client(stub_uc: ImportStubUsecase, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> TestClient:  # noqa: ARG001
    monkeypatch.setenv("CRAWLER_DB_PATH", str(tmp_path / "crawler.db"))
    monkeypatch.setenv("CRAWLER_OVERRIDES_FILE", str(tmp_path / "overrides.json"))
    monkeypatch.setenv("TG_BOT_DB_PATH", str(tmp_path / "tg_bot.db"))
    monkeypatch.setenv("TG_BOT_POLL_OFFSET_PATH", str(tmp_path / "tg_bot_offset.json"))
    monkeypatch.setenv("BLOB_STORE_DIR", str(tmp_path / "blob"))
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(tmp_path / "deadletter"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin.json"))

    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    with TestClient(app) as c:
        yield c


def test_unwrap_uc_preserves_error_details() -> None:
    ok, data, error = crawler_api._unwrap_uc(
        {
            "ok": False,
            "error": {
                "code": "IMPORT_SOURCE_IDENTITY_CONFLICT",
                "message": "conflict",
                "details": {"row_number": 3, "columns": ["tid"]},
            },
        }
    )

    assert ok is False
    assert data is None
    assert error == {
        "code": "IMPORT_SOURCE_IDENTITY_CONFLICT",
        "message": "conflict",
        "details": {"row_number": 3, "columns": ["tid"]},
    }


def test_import_preview_route_uses_usecase_and_envelope(client: TestClient, stub_uc: ImportStubUsecase) -> None:
    stub_uc._set("import_preview", {"ok": True, "data": {"import_id": "imp-1", "insert_rows": 1}, "error": None})

    response = client.post(
        "/admin/crawler/api/import/preview",
        files={"file": ("legacy.csv", b"website,title,tid,magnet,detail_url\n", "text/csv")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["data"] == {"import_id": "imp-1", "insert_rows": 1}
    assert stub_uc.calls == [("import_preview", {"filename": "legacy.csv"})]


def test_import_apply_route_requires_confirm_and_returns_queued_job(client: TestClient, stub_uc: ImportStubUsecase) -> None:
    stub_uc._set(
        "import_apply",
        {
            "ok": True,
            "data": {
                "job_id": "job-1",
                "import_id": "imp-1",
                "status": "queued",
                "phase": None,
                "progress_rows": 0,
                "total_rows": None,
                "started_at": None,
                "finished_at": None,
                "result": None,
                "error": None,
            },
            "error": None,
        },
    )

    response = client.post("/admin/crawler/api/import/apply", json={"import_id": "imp-1", "confirm": True})

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["data"]["status"] == "queued"
    assert stub_uc.calls == [("import_apply", {"import_id": "imp-1", "confirm": True})]


def test_import_job_route_preserves_error_details(client: TestClient, stub_uc: ImportStubUsecase) -> None:
    stub_uc._set(
        "import_job_status",
        {
            "ok": False,
            "error": {
                "code": "IMPORT_JOB_NOT_FOUND",
                "message": "missing",
                "details": {"job_id": "missing"},
            },
        },
    )

    response = client.get("/admin/crawler/api/import/jobs/missing")

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is False
    assert body["error"] == {"code": "IMPORT_JOB_NOT_FOUND", "message": "missing", "details": {"job_id": "missing"}}
    assert stub_uc.calls == [("import_job_status", {"job_id": "missing"})]


def test_import_active_job_route_uses_dedicated_usecase(client: TestClient, stub_uc: ImportStubUsecase) -> None:
    stub_uc._set("import_active_job", {"ok": True, "data": {"active": False, "job": None}, "error": None})

    response = client.get("/admin/crawler/api/import/jobs/active")

    assert response.status_code == 200
    assert response.json()["data"] == {"active": False, "job": None}
    assert stub_uc.calls == [("import_active_job", {})]


@pytest.fixture()
def real_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> TestClient:
    monkeypatch.setenv("CRAWLER_DB_PATH", str(tmp_path / "crawler.db"))
    monkeypatch.setenv("CRAWLER_OVERRIDES_FILE", str(tmp_path / "overrides.json"))
    monkeypatch.setenv("TG_BOT_DB_PATH", str(tmp_path / "tg_bot.db"))
    monkeypatch.setenv("TG_BOT_POLL_OFFSET_PATH", str(tmp_path / "tg_bot_offset.json"))
    monkeypatch.setenv("BLOB_STORE_DIR", str(tmp_path / "blob"))
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(tmp_path / "deadletter"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin.json"))
    monkeypatch.setenv("CRAWLER_IMPORT_TMP_DIR", str(tmp_path / "imports"))

    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    with TestClient(app) as c:
        yield c


def _poll_job_terminal(client: TestClient, job_id: str) -> dict[str, Any]:
    """轮询 job 状态直到终态（succeeded/failed），返回终态 job data。"""
    for _ in range(40):
        status_resp = client.get(f"/admin/crawler/api/import/jobs/{job_id}")
        assert status_resp.status_code == 200
        status_body = status_resp.json()
        assert status_body["success"] is True
        terminal = status_body["data"]
        if terminal["status"] in {"succeeded", "failed"}:
            return terminal
        time.sleep(0.05)
    raise AssertionError(f"import job {job_id} did not reach terminal state")


def test_real_import_preview_apply_and_job_status_flow(real_client: TestClient) -> None:
    # preview 现在走后台 job：POST 立即返回 queued preview job，统计在 job 成功后的 preview 字段。
    preview_resp = real_client.post(
        "/admin/crawler/api/import/preview",
        files={
            "file": (
                "legacy.csv",
                b"website,title,tid,magnet,detail_url,sub_type\n"
                b"sehuatang,Real Flow Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
                b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n",
                "text/csv",
            )
        },
    )
    assert preview_resp.status_code == 200
    preview_body = preview_resp.json()
    assert preview_body["success"] is True
    preview_job = preview_body["data"]
    assert preview_job["status"] == "queued"
    assert preview_job["phase"] is None
    assert preview_job["import_id"].startswith("imp_")

    preview_terminal = _poll_job_terminal(real_client, preview_job["job_id"])
    assert preview_terminal["status"] == "succeeded"
    preview = preview_terminal["preview"]
    assert preview["insert_rows"] == 1
    assert preview["import_id"] == preview_job["import_id"]

    apply_resp = real_client.post("/admin/crawler/api/import/apply", json={"import_id": preview_job["import_id"], "confirm": True})
    assert apply_resp.status_code == 200
    apply_body = apply_resp.json()
    assert apply_body["success"] is True
    job = apply_body["data"]
    assert job["status"] == "queued"
    assert job["phase"] is None

    terminal = _poll_job_terminal(real_client, job["job_id"])
    assert terminal["status"] == "succeeded"
    assert terminal["phase"] == "done"
    assert terminal["result"]["insert_rows"] == 1


def test_real_import_active_job_returns_stable_envelope(real_client: TestClient) -> None:
    response = real_client.get("/admin/crawler/api/import/jobs/active")

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["data"] == {"active": False, "job": None}


def test_real_import_active_job_returns_newest_queued_job(real_client: TestClient) -> None:
    runtime = real_client.app.state.crawler_import
    queued = runtime.jobs.create(import_id="imp-active", total_rows=3, kind="preview")

    response = real_client.get("/admin/crawler/api/import/jobs/active")

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["data"] == {
        "active": True,
        "job": {
            "job_id": queued.job_id,
            "import_id": "imp-active",
            "kind": "preview",
            "status": "queued",
            "phase": None,
            "progress_rows": 0,
            "total_rows": 3,
            "started_at": None,
            "finished_at": None,
            "result": None,
            "preview": None,
            "error": None,
        },
    }


def test_real_import_preview_errors_use_frozen_issue_shape(real_client: TestClient) -> None:
    response = real_client.post(
        "/admin/crawler/api/import/preview",
        files={
            "file": (
                "legacy.csv",
                b"website,title,tid,magnet,detail_url,sub_type\n"
                b"unknown,Invalid Source,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
                b"https://example.invalid/detail,movie\n",
                "text/csv",
            )
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    preview_job = body["data"]
    assert preview_job["status"] == "queued"

    # preview 分类跑完（含 blocking 校验错误）仍是 succeeded；错误落在 preview 字段。
    terminal = _poll_job_terminal(real_client, preview_job["job_id"])
    assert terminal["status"] == "succeeded"
    issue = terminal["preview"]["errors"][0]
    assert issue["row"] == 1
    assert issue["code"] == "INVALID_IMPORT_SOURCE"
    assert issue["source"] == "unknown"
    assert "row_number" not in issue


def test_import_routes_return_unauthorized_without_admin_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    monkeypatch.setenv("CRAWLER_DB_PATH", str(tmp_path / "crawler.db"))
    monkeypatch.setenv("CRAWLER_OVERRIDES_FILE", str(tmp_path / "overrides.json"))
    monkeypatch.setenv("TG_BOT_DB_PATH", str(tmp_path / "tg_bot.db"))
    monkeypatch.setenv("TG_BOT_POLL_OFFSET_PATH", str(tmp_path / "tg_bot_offset.json"))
    monkeypatch.setenv("BLOB_STORE_DIR", str(tmp_path / "blob"))
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(tmp_path / "deadletter"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin.json"))

    app = create_app()
    with TestClient(app) as unauthenticated:
        preview = unauthenticated.post(
            "/admin/crawler/api/import/preview",
            files={"file": ("legacy.csv", b"website,title,tid,magnet,detail_url\n", "text/csv")},
        )
        apply = unauthenticated.post("/admin/crawler/api/import/apply", json={"import_id": "imp-1", "confirm": True})
        job = unauthenticated.get("/admin/crawler/api/import/jobs/job-1")

    assert preview.status_code in {401, 403}
    assert apply.status_code in {401, 403}
    assert job.status_code in {401, 403}
