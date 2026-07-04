from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from bootstrap.http_errors import register_exception_handlers


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    register_exception_handlers(app=app, settings=SimpleNamespace())

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    app.state.netdisk_rapid = SimpleNamespace(facade=SimpleNamespace())
    return TestClient(app)


def test_invalid_request_body_returns_envelope_with_stable_validation_code() -> None:
    with _client() as client:
        # openlist_path 缺少必填的 path 字段 -> pydantic 校验失败
        resp = client.post(
            "/api/netdisk-rapid/tasks",
            json={"source_type": "openlist_path", "target_type": "115_normal", "target_cid": "0"},
        )

    assert resp.status_code == 422
    body = resp.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_missing_required_field_error_is_not_raw_detail_list() -> None:
    with _client() as client:
        resp = client.post(
            "/api/netdisk-rapid/tasks",
            json={"source_type": "share_url", "target_type": "115_normal", "target_cid": "0"},
        )

    body = resp.json()
    # 不再是 FastAPI 默认的 {"detail": [...]} 裸形态
    assert "detail" not in body or not isinstance(body.get("detail"), list)
    assert body["error"]["code"] == "VALIDATION_ERROR"
