from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from services.netdisk_rapid.openlist_capabilities import OpenListCapabilities, OpenListProviderCapability


class _FakeGateway:
    def __init__(self, capabilities: OpenListCapabilities) -> None:
        self._capabilities = capabilities
        self.refresh_values: list[bool] = []

    async def get_capabilities(self, refresh: bool = False) -> OpenListCapabilities:
        self.refresh_values.append(refresh)
        return self._capabilities


def _client(*, gateway_builder=None, settings: SimpleNamespace | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(router)

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.state.settings = settings or SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="https://stored.example",
        NETDISK_RAPID_OPENLIST_TOKEN="stored-token",
    )
    if gateway_builder is not None:
        app.state._probe_gateway_builder = gateway_builder
    return TestClient(app)


def test_probe_uses_form_values_and_returns_capability_view() -> None:
    captured: dict[str, str] = {}

    def _builder(*, base_url: str, token: str):
        captured["base_url"] = base_url
        captured["token"] = token
        return _FakeGateway(
            OpenListCapabilities(
                mode="discovered",
                providers=(OpenListProviderCapability("quark_share", True, True, None),),
                checked_at=datetime(2026, 7, 25, tzinfo=UTC),
            )
        )

    with _client(gateway_builder=_builder) as client:
        resp = client.post(
            "/api/netdisk-rapid/capabilities/probe",
            json={"base_url": "https://form.example", "token": "form-token"},
        )

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert captured == {"base_url": "https://form.example", "token": "form-token"}
    assert data["mode"] == "discovered"
    assert data["providers"][0]["provider"] == "quark_share"
    assert data["providers"][0]["status"] == "ready"


def test_probe_falls_back_to_stored_token_when_masked() -> None:
    captured: dict[str, str] = {}

    def _builder(*, base_url: str, token: str):
        captured["base_url"] = base_url
        captured["token"] = token
        return _FakeGateway(OpenListCapabilities("legacy_create_probe", (), datetime(2026, 7, 25, tzinfo=UTC)))

    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="https://stored.example",
        NETDISK_RAPID_OPENLIST_TOKEN="stored-token",
    )
    with _client(gateway_builder=_builder, settings=settings) as client:
        resp = client.post(
            "/api/netdisk-rapid/capabilities/probe",
            json={"base_url": "https://form.example", "token": "****"},
        )

    assert resp.status_code == 200
    # masked token → fall back to stored real token; base_url still from form.
    assert captured == {"base_url": "https://form.example", "token": "stored-token"}


def test_probe_falls_back_to_stored_base_url_when_blank() -> None:
    captured: dict[str, str] = {}

    def _builder(*, base_url: str, token: str):
        captured["base_url"] = base_url
        captured["token"] = token
        return _FakeGateway(OpenListCapabilities("legacy_create_probe", (), datetime(2026, 7, 25, tzinfo=UTC)))

    with _client(gateway_builder=_builder) as client:
        resp = client.post(
            "/api/netdisk-rapid/capabilities/probe",
            json={"base_url": "", "token": "form-token"},
        )

    assert resp.status_code == 200
    assert captured["base_url"] == "https://stored.example"
    assert captured["token"] == "form-token"


def test_probe_requires_base_url_and_token() -> None:
    # Empty stored settings → nothing to fall back to → must fail fast.
    empty = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="",
        NETDISK_RAPID_OPENLIST_TOKEN="",
    )
    with _client(settings=empty) as client:
        resp = client.post("/api/netdisk-rapid/capabilities/probe", json={"base_url": "", "token": "****"})

    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "RAPID_PROBE_CONFIG_MISSING"


def test_probe_redacts_and_maps_gateway_error() -> None:
    from services.netdisk_rapid.errors import NetdiskRapidError

    def _builder(*, base_url: str, token: str):
        class _Boom:
            async def get_capabilities(self, refresh: bool = False):
                raise NetdiskRapidError("OPENLIST_AUTH_FAILED", "token=secret https://upstream.invalid")

        return _Boom()

    with _client(gateway_builder=_builder) as client:
        resp = client.post(
            "/api/netdisk-rapid/capabilities/probe",
            json={"base_url": "https://form.example", "token": "form-token"},
        )

    assert resp.status_code == 400
    body = resp.json()
    assert body["error"]["code"] == "OPENLIST_AUTH_FAILED"
    assert "secret" not in str(body)
    assert "upstream.invalid" not in str(body)
