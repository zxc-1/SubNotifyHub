import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from core.storage.blob_store import AsyncMemoryKVStore


def _native_auth(auth_class, *, version="session-A", must_change=lambda: False):
    from forward_bridge.native_auth import NativeBridgeAuth

    return NativeBridgeAuth(
        usecase_provider=auth_class,
        settings_provider=lambda: SimpleNamespace(ADMIN_USERNAME="admin"),
        load_record=lambda **_: {"username": "admin", "session_version": version, "must_change_password": must_change()},
        backend_provider=lambda: SimpleNamespace(backend_instance_id="native:fixture"),
    )


@pytest.mark.asyncio
async def test_native_bridge_refuses_initial_password_and_bounds_failed_login_attempts():
    from forward_bridge.login_guard import reset_login_guard

    attempts = 0
    now = 0.0
    must_change = False
    version = "session-A"
    reset_login_guard(clock=lambda: now)

    class Auth:
        async def login(self, username, password):
            nonlocal attempts
            attempts += 1
            return SimpleNamespace(ok=password == "correct", must_change_password=must_change, session_version=version)

    auth = _native_auth(Auth, version=version, must_change=lambda: must_change)
    for _ in range(5):
        with pytest.raises(HTTPException) as error:
            await auth.login("admin", "wrong", source_ip="test-ip")
        assert error.value.status_code == 401
    with pytest.raises(HTTPException) as error:
        await auth.login("admin", "correct", source_ip="test-ip")
    assert (error.value.status_code, error.value.headers["Retry-After"], attempts) == (429, "600", 5)

    now = 601.0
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
async def test_native_login_records_each_attempt_before_checking_the_password_and_counts_per_source_ip():
    """原生登录和走 MediaHelp 的 Forward / Rex 登录共用一个限流器：按来源 IP 计数（不分用户名），先记一次失败再校验密码，
    同一来源并发的请求最多 5 个真的去校验；别的来源不受影响。"""
    from forward_bridge.login_guard import reset_login_guard

    reset_login_guard(clock=lambda: 0.0)
    verified = 0
    release = asyncio.Event()

    class Auth:
        async def login(self, username, password):
            nonlocal verified
            verified += 1
            await release.wait()
            return SimpleNamespace(ok=False, must_change_password=False, session_version="session-A")

    auth = _native_auth(Auth)
    racing = [asyncio.create_task(auth.login(f"user-{index}", "wrong", source_ip="10.0.0.1")) for index in range(8)]
    await asyncio.sleep(0)
    assert verified == 5
    release.set()
    outcomes = await asyncio.gather(*racing, return_exceptions=True)
    assert sorted(outcome.status_code for outcome in outcomes) == [401] * 5 + [429] * 3
    with pytest.raises(HTTPException) as error:
        await auth.login("another-user", "wrong", source_ip="10.0.0.2")
    assert error.value.status_code == 401 and verified == 6


@pytest.mark.asyncio
async def test_native_login_failures_that_are_not_the_users_fault_do_not_count_and_success_clears_the_count():
    from core.exceptions.base import ConfigurationError
    from forward_bridge.login_guard import get_login_guard, reset_login_guard

    reset_login_guard(clock=lambda: 0.0)
    outcome = "unavailable"

    class Auth:
        async def login(self, username, password):
            if outcome == "unavailable":
                raise ConfigurationError("admin credentials file is unreadable")
            return SimpleNamespace(ok=outcome in {"ok", "must_change"}, must_change_password=outcome == "must_change", session_version="session-A")

    auth = _native_auth(Auth, must_change=lambda: outcome == "must_change")
    for _ in range(6):
        with pytest.raises(HTTPException) as error:
            await auth.login("admin", "correct", source_ip="10.0.0.3")
        assert error.value.status_code == 503
    outcome = "must_change"
    with pytest.raises(HTTPException) as error:
        await auth.login("admin", "correct", source_ip="10.0.0.3")
    assert error.value.status_code == 403 and get_login_guard().retry_after("10.0.0.3") == 0
    outcome = "wrong"
    for _ in range(4):
        with pytest.raises(HTTPException):
            await auth.login("admin", "wrong", source_ip="10.0.0.3")
    outcome = "ok"
    assert (await auth.login("admin", "correct", source_ip="10.0.0.3"))["username"] == "admin"
    outcome = "wrong"
    for _ in range(4):
        with pytest.raises(HTTPException) as error:
            await auth.login("admin", "wrong", source_ip="10.0.0.3")
        assert error.value.status_code == 401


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
