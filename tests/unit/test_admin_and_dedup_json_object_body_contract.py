from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/admin/login"),
        ("POST", "/admin/api/hotlist/add"),
        ("PUT", "/admin/api/dedup/notify/config"),
    ],
)
def test_json_body_endpoints_reject_non_object_json(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path, json=[])

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["message"] == "JSON_OBJECT_REQUIRED"
