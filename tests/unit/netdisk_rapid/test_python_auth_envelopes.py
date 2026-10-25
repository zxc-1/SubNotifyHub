from __future__ import annotations

from types import SimpleNamespace

import pytest

from domain.netdisk_connections.models import CredentialPayload
from integrations.netdisk_connections.providers.aliyun import AliyunAuthProvider
from integrations.netdisk_connections.providers.generic import _health_envelope_error, _token_envelope_error
from integrations.netdisk_connections.providers.pikpak import PikPakAuthProvider


@pytest.mark.parametrize(
    "raw,expected",
    [
        ({"error": "denied", "error_code": 429}, "AUTH_PROVIDER_UNAUTHORIZED"),
        ({"error": {"code": 429}, "status": 401}, "AUTH_PROVIDER_RATE_LIMITED"),
        ({"error": {"code": 200}}, "AUTH_PROVIDER_UNAUTHORIZED"),
        ({"status": 503, "code": 429}, "AUTH_PROVIDER_UPSTREAM_FAILED"),
        ({"success": False, "data": {"code": 429}}, "AUTH_PROVIDER_UNAUTHORIZED"),
        ({"code": True, "ok": True, "payload": {"data": {"errorCode": 403}}}, "AUTH_PROVIDER_UNAUTHORIZED"),
        ({"error": False, "code": 0, "data": {"access_token": "synthetic"}}, None),
    ],
)
def test_token_envelope_preserves_first_explicit_failure_priority(raw, expected) -> None:
    assert _token_envelope_error(raw) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ({"error": "denied", "code": 429}, "AUTH_PROVIDER_RATE_LIMITED"),
        ({"ok": False, "result": {"status": 503}}, "AUTH_PROVIDER_UPSTREAM_FAILED"),
        ({"error": "access_token_expired", "state": False}, "AUTH_PROVIDER_UNAUTHORIZED"),
        ({"error": {}, "healthy": True}, "AUTH_PROVIDER_UNAVAILABLE"),
        ({"error": None, "status": 200, "ok": True}, None),
        ({"healthy": False, "payload": {"errorCode": 403}}, "AUTH_PROVIDER_UNAUTHORIZED"),
        ({"status": "ACTIVE"}, "AUTH_PROVIDER_UNAVAILABLE"),
    ],
)
def test_health_envelope_preserves_rate_upstream_auth_priority(raw, expected) -> None:
    assert _health_envelope_error(raw) == expected


def test_nested_envelope_depth_bounds_preserve_token_and_health_semantics() -> None:
    nested = {"code": 429}
    for _ in range(4):
        nested = {"data": nested}
    assert _token_envelope_error(nested) is None
    assert _health_envelope_error(nested) == "AUTH_PROVIDER_UNAVAILABLE"


class Client:
    def __init__(self, raw, status=200):
        self.raw = raw
        self.status = status
        self.calls = []

    async def request(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return SimpleNamespace(status_code=self.status, json=lambda: self.raw)

    get = post = request


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider_type,raw,principal,code",
    [
        (AliyunAuthProvider, {"status": "enabled", "state": "", "user_id": "account-1"}, "account-1", "OK"),
        (AliyunAuthProvider, {"status": "enabled", "state": "", "user_id": "account-1", "code": 429}, None, "AUTH_PROVIDER_RATE_LIMITED"),
        (AliyunAuthProvider, {"status": "enabled", "user": {"user_id": "nested"}}, None, "AUTH_PROVIDER_UNAVAILABLE"),
        (AliyunAuthProvider, {"status": "enabled", "state": False, "user_id": "account-1"}, None, "AUTH_PROVIDER_UNAVAILABLE"),
        (PikPakAuthProvider, {"status": "ACTIVE", "sub": "account-1"}, "account-1", "OK"),
        (PikPakAuthProvider, {"status": "DISABLED", "sub": "account-1"}, None, "AUTH_PROVIDER_UNAVAILABLE"),
        (PikPakAuthProvider, {"status": "ACTIVE", "sub": "account-1", "error_code": 16}, None, "AUTH_PROVIDER_UNAUTHORIZED"),
        (PikPakAuthProvider, {"status": "ACTIVE", "error_code": 16, "code": 429}, None, "AUTH_PROVIDER_RATE_LIMITED"),
        (PikPakAuthProvider, {"status": "ACTIVE", "user": {"sub": "nested"}}, None, "AUTH_PROVIDER_UNAVAILABLE"),
    ],
)
async def test_provider_web_health_validates_identity_and_failure_markers(provider_type, raw, principal, code) -> None:
    client = Client(raw)
    provider = provider_type(client=client)
    result, actual_principal = await provider._health_probe({"access_token": "synthetic-access"})
    assert result.code == code
    assert result.healthy is (code == "OK")
    assert actual_principal == principal
    assert client.calls[0][1]["follow_redirects"] is False
    assert client.calls[0][1]["headers"]["Authorization"] == "Bearer synthetic-access"
    if code == "OK":
        assert result.capabilities == provider.verified_capabilities


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_type,principal_key", [(AliyunAuthProvider, "user_id"), (PikPakAuthProvider, "sub")])
@pytest.mark.parametrize("principal", [True, "", " account", "account\n", "x" * 257])
async def test_provider_web_health_rejects_ambiguous_principals(provider_type, principal_key, principal) -> None:
    result, actual_principal = await provider_type(client=Client({principal_key: principal}))._health_probe({"access_token": "synthetic"})
    assert result.healthy is False
    assert result.code == "AUTH_PROVIDER_UNAVAILABLE"
    assert actual_principal is None


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_type", [AliyunAuthProvider, PikPakAuthProvider])
async def test_provider_health_keeps_principal_mismatch_failure(provider_type) -> None:
    key = "user_id" if provider_type is AliyunAuthProvider else "sub"
    provider = provider_type(client=Client({key: "different-account"}))
    result = await provider.health(CredentialPayload({"refresh_token": "synthetic-refresh", "access_token": "synthetic-access"}, principal_key="saved-account"))
    assert result.code == "ACCOUNT_PRINCIPAL_MISMATCH"
    assert result.healthy is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "raw,expected",
    [
        ({"sub": "official-account", "status": "ACTIVE"}, "official-account"),
        ({"sub": "official-account", "user_id": "other-account"}, None),
        ({"sub": True}, None),
        ({"sub": " account"}, None),
    ],
)
async def test_thunder_health_reads_official_sub_and_rejects_ambiguous_identity(raw, expected):
    from integrations.netdisk_connections.providers.thunder import ThunderAuthProvider

    result, principal = await ThunderAuthProvider(client=Client(raw))._health_probe({"access_token": "synthetic"})
    assert result.healthy is (expected is not None)
    assert principal == expected
