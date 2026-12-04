from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from core.storage.blob_store import AsyncMemoryKVStore


@pytest.mark.asyncio
async def test_native_bridge_refuses_initial_password_and_bounds_failed_login_attempts():
    from forward_bridge.native_auth import NativeBridgeAuth

    attempts = 0
    now = 0
    must_change = False
    version = "session-A"

    class Auth:
        async def login(self, username, password):
            nonlocal attempts
            attempts += 1
            return SimpleNamespace(ok=password == "correct", must_change_password=must_change, session_version=version)

    auth = NativeBridgeAuth(
        usecase_provider=Auth,
        settings_provider=lambda: SimpleNamespace(ADMIN_USERNAME="admin"),
        load_record=lambda **_: {"username": "admin", "session_version": version, "must_change_password": must_change},
        backend_provider=lambda: SimpleNamespace(backend_instance_id="native:fixture"),
        clock=lambda: now,
    )
    for _ in range(10):
        with pytest.raises(HTTPException) as error:
            await auth.login("admin", "wrong", source_ip="test-ip")
        assert error.value.status_code == 401
    with pytest.raises(HTTPException) as error:
        await auth.login("admin", "correct", source_ip="test-ip")
    assert error.value.status_code == 429 and attempts == 10

    now = 301
    must_change = True
    with pytest.raises(HTTPException) as error:
        await auth.login("admin", "correct", source_ip="test-ip")
    assert error.value.status_code == 403

    must_change = False
    assert await auth.login("admin", "correct", source_ip="test-ip") == {
        "username": "admin",
        "session_version": version,
        "backend_instance_id": "native:fixture",
    }


@pytest.mark.asyncio
async def test_rex_native_tokens_cannot_cross_credential_revisions_or_backends():
    from rex_bridge.auth import RexBinding, RexSessions

    store = AsyncMemoryKVStore()
    sessions = RexSessions(lambda: store)
    native = RexBinding("alice", "native:fixture", backend="native", session_version="v1")
    legacy = RexBinding("alice", "https://upstream.example.test", "legacy")
    native_token = await sessions.issue(native, ttl_sec=300)
    legacy_token = await sessions.issue(legacy, ttl_sec=300)
    assert await RexSessions(lambda: store).authenticate(native_token, native) == native
    changed = RexBinding("alice", "native:fixture", backend="native", session_version="v2")
    for token, binding in ((native_token, legacy), (legacy_token, native), (native_token, changed)):
        with pytest.raises(HTTPException) as error:
            await sessions.authenticate(token, binding)
        assert error.value.status_code == 401
