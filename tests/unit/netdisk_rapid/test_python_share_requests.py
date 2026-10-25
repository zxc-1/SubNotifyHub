from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from bootstrap.http_errors_validation import register_validation_exception_handler

pytestmark = pytest.mark.asyncio


class UnavailableRuntime:
    def __getattr__(self, name):
        raise AssertionError(f"invalid request reached Rapid runtime: {name}")


def app_for_validation():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "synthetic-admin"
    app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    app.state.netdisk_rapid = UnavailableRuntime()
    register_validation_exception_handler(app=app)
    return app


@pytest.mark.parametrize("path", ["/shares/list", "/shares/selection"])
async def test_malformed_share_json_returns_validation_envelope_before_runtime(path):
    app = app_for_validation()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app, raise_app_exceptions=False), base_url="http://test") as client:
        response = await client.post("/api/netdisk-rapid" + path, content="{", headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    "path,body",
    [
        ("/shares/list", {"raw_url": "  "}),
        ("/shares/list", {"raw_url": "https://123pan.com/s/synthetic", "password": {"value": "synthetic-secret"}}),
        ("/shares/list", {"raw_url": "https://123pan.com/s/synthetic", "cid": []}),
        ("/shares/selection", {"raw_url": "https://123pan.com/s/synthetic", "refs": []}),
        ("/shares/selection", {"raw_url": "https://123pan.com/s/synthetic", "refs": [None]}),
        ("/shares/selection", {"raw_url": "https://123pan.com/s/synthetic", "refs": ["  "]}),
        ("/shares/selection", {"raw_url": "https://123pan.com/s/synthetic", "refs": ["file"], "directory": "true"}),
        ("/shares/selection", {"raw_url": "https://123pan.com/s/synthetic", "refs": ["file"], "target_cid": "invalid"}),
        ("/sources/quark", {"values": {"cookie": {"value": "synthetic-secret"}}}),
        ("/sources/quark", {"values": {}, "unsupported": "synthetic-secret"}),
    ],
)
async def test_share_request_fields_are_validated_without_runtime_or_secret_echo(path, body):
    app = app_for_validation()
    method = "PUT" if path.startswith("/sources/") else "POST"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app, raise_app_exceptions=False), base_url="http://test") as client:
        response = await client.request(method, "/api/netdisk-rapid" + path, json=body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "synthetic-secret" not in response.text


async def test_share_requests_publish_body_schemas_in_openapi():
    schema = app_for_validation().openapi()
    for path, method in (("/shares/list", "post"), ("/shares/selection", "post"), ("/sources/{provider_id}", "put")):
        operation = schema["paths"]["/api/netdisk-rapid" + path][method]
        assert operation["requestBody"]["required"] is True
        assert "$ref" in operation["requestBody"]["content"]["application/json"]["schema"]
    assert "synthetic-secret" not in json.dumps(schema)
