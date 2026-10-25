from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import probe_openlist_capabilities, router


def _client(*, gateway_builder: Mock | None = None, settings: object | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "admin"
    app.state.settings = settings or SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    if gateway_builder is not None:
        app.state._probe_gateway_builder = gateway_builder
    return TestClient(app)


@pytest.mark.parametrize(
    "payload",
    [
        {"base_url": "https://form.example", "token": "form-secret"},
        {"base_url": "https://form.example", "token": "****"},
        {"base_url": "", "token": "form-secret"},
        {},
    ],
)
def test_retired_probe_never_builds_gateway_or_echoes_credentials(payload: dict[str, str]) -> None:
    builder = Mock(side_effect=AssertionError("retired probe must not construct a gateway"))
    with _client(gateway_builder=builder) as client:
        response = client.post("/api/netdisk-rapid/capabilities/probe", json=payload)

    assert response.status_code == 410
    assert response.json()["error"]["code"] == "OPENLIST_RETIRED"
    assert "form-secret" not in response.text
    assert "https://form.example" not in response.text
    builder.assert_not_called()


@pytest.mark.asyncio
async def test_retired_probe_does_not_read_body_or_settings() -> None:
    class UnreadableSettings:
        def __getattribute__(self, key: str):
            raise AssertionError(f"retired probe must not read settings: {key}")

    body_reader = AsyncMock(side_effect=AssertionError("retired probe must not parse its body"))
    request = SimpleNamespace(json=body_reader, app=SimpleNamespace(state=SimpleNamespace(settings=UnreadableSettings())))
    response = await probe_openlist_capabilities(request)

    assert response.status_code == 410
    body_reader.assert_not_called()


def test_retired_probe_rejects_invalid_json_before_parsing() -> None:
    with _client() as client:
        response = client.post("/api/netdisk-rapid/capabilities/probe", content="{", headers={"content-type": "application/json"})
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "OPENLIST_RETIRED"
