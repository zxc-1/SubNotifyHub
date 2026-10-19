import hashlib
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

import rex_bridge.auth as auth
import rex_bridge.service as service_module
from core.cache import persist_cache
from core.storage.blob_store import AsyncMemoryKVStore, AsyncSQLiteKVStore
from rex_bridge.auth import RexBinding, RexSessions


def session_key(token):
    return "rex:session:v1:" + hashlib.sha256(token.encode()).hexdigest()


def test_session_policy_defaults_to_thirty_days_independently_of_upstream(monkeypatch):
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(FORWARD_BRIDGE_TOKEN_TTL=60))
    assert auth.session_ttl() == 30 * 86400
    assert auth.session_auto_renew() is True


@pytest.mark.parametrize("days", [1, 7, 30, 365])
def test_session_policy_uses_configured_days(monkeypatch, days):
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(REX_SESSION_TTL_DAYS=days))
    assert auth.session_ttl() == days * 86400


@pytest.mark.parametrize("days", [0, -1, 366, True, 1.5, "30", None])
def test_invalid_session_policy_fails_explicitly(monkeypatch, days):
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(REX_SESSION_TTL_DAYS=days))
    with pytest.raises(HTTPException) as error:
        auth.session_ttl()
    assert error.value.status_code == 503


@pytest.mark.asyncio
async def test_valid_session_renews_same_token_only_in_latter_half_of_window():
    kv = AsyncMemoryKVStore()
    now = [1000.0]
    sessions = RexSessions(lambda: kv, now=lambda: now[0])
    binding = RexBinding("sample-user", "http://mediahelp.test")
    token = await sessions.issue(binding, ttl_sec=60)
    write = kv.set_json
    kv.set_json = AsyncMock(wraps=write)

    now[0] = 1029.0
    assert await sessions.authenticate(token, binding, renew_ttl_sec=60) == binding
    kv.set_json.assert_not_awaited()
    now[0] = 1030.0
    assert await sessions.authenticate(token, binding, renew_ttl_sec=60) == binding
    saved = await kv.get_json(session_key(token))
    assert saved["expires_at"] == 1090.0
    assert saved["version"] == 2
    assert token not in json.dumps(saved)
    kv.set_json.assert_awaited_once_with(session_key(token), saved, ttl_sec=60)

    now[0] = 1061.0
    assert await RexSessions(lambda: kv, now=lambda: now[0]).authenticate(token, binding) == binding
    now[0] = 1090.0
    with pytest.raises(HTTPException) as error:
        await sessions.authenticate(token, binding, renew_ttl_sec=60)
    assert error.value.status_code == 401
    assert kv.set_json.await_count == 1


@pytest.mark.asyncio
async def test_disabled_renewal_keeps_original_deadline():
    kv = AsyncMemoryKVStore()
    now = [1000.0]
    sessions = RexSessions(lambda: kv, now=lambda: now[0])
    binding = RexBinding("sample-user", "http://mediahelp.test")
    token = await sessions.issue(binding, ttl_sec=60)
    now[0] = 1040.0
    await sessions.authenticate(token, binding)
    assert (await kv.get_json(session_key(token)))["expires_at"] == 1060.0
    now[0] = 1060.0
    with pytest.raises(HTTPException) as error:
        await sessions.authenticate(token, binding)
    assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_password_change_invalidates_session_without_exposing_credentials():
    kv = AsyncMemoryKVStore()
    now = [1000.0]
    sessions = RexSessions(lambda: kv, now=lambda: now[0])
    binding = RexBinding("sample-user", "http://mediahelp.test", password="synthetic-old-password")
    token = await sessions.issue(binding, ttl_sec=60)
    original = await kv.get_json(session_key(token))
    assert binding.password not in repr(binding) + json.dumps(original)
    assert token not in json.dumps(original)
    now[0] = 1040.0
    changed = RexBinding(binding.username, binding.base, password="synthetic-new-password")
    with pytest.raises(HTTPException) as error:
        await sessions.authenticate(token, changed, renew_ttl_sec=60)
    assert error.value.status_code == 401
    assert await kv.get_json(session_key(token)) == original


@pytest.mark.asyncio
async def test_legacy_session_requires_login_and_cannot_be_renewed():
    kv = AsyncMemoryKVStore()
    binding = RexBinding("sample-user", "http://mediahelp.test")
    token = "a" * 43
    original = {"version": 1, "username": binding.username, "base": binding.base, "expires_at": 2000.0}
    await kv.set_json(session_key(token), original)
    sessions = RexSessions(lambda: kv, now=lambda: 1000.0)
    with pytest.raises(HTTPException) as error:
        await sessions.authenticate(token, binding, renew_ttl_sec=60)
    assert error.value.status_code == 401
    assert await kv.get_json(session_key(token)) == original


@pytest.mark.asyncio
async def test_renewal_write_failure_returns_unavailable_and_keeps_deadline():
    kv = AsyncMemoryKVStore()
    now = [1000.0]
    sessions = RexSessions(lambda: kv, now=lambda: now[0])
    binding = RexBinding("sample-user", "http://mediahelp.test")
    token = await sessions.issue(binding, ttl_sec=60)
    now[0] = 1040.0
    kv.set_json = AsyncMock(side_effect=OSError("synthetic storage failure"))
    with pytest.raises(HTTPException) as error:
        await sessions.authenticate(token, binding, renew_ttl_sec=60)
    assert error.value.status_code == 503
    assert (await kv.get_json(session_key(token)))["expires_at"] == 1060.0


@pytest.mark.asyncio
async def test_sqlite_renewal_survives_new_instance_and_original_deadline(tmp_path, monkeypatch):
    db_path = tmp_path / "renewable.db"
    now = [1_700_000_000.0]
    monkeypatch.setattr(persist_cache, "_db_path", lambda: str(db_path))
    monkeypatch.setattr(persist_cache, "get_settings", lambda: SimpleNamespace(KV_CACHE_MAX_BYTES=8192))
    monkeypatch.setattr(persist_cache.time, "time", lambda: now[0])
    binding = RexBinding("sample-user", "http://mediahelp.test")
    sessions = RexSessions(lambda: AsyncSQLiteKVStore(strict=True), now=lambda: now[0])
    try:
        token = await sessions.issue(binding, ttl_sec=60)
        now[0] += 40
        await sessions.authenticate(token, binding, renew_ttl_sec=60)
        with sqlite3.connect(db_path) as connection:
            key, value, expiry = connection.execute("SELECT k, v, exp_ts FROM kv_cache").fetchone()
        assert key == session_key(token)
        assert json.loads(value)["expires_at"] == expiry == now[0] + 60
        persist_cache.close_cache_db()
        now[0] += 21
        restarted = RexSessions(lambda: AsyncSQLiteKVStore(strict=True), now=lambda: now[0])
        assert await restarted.authenticate(token, binding) == binding
    finally:
        persist_cache.close_cache_db()


@pytest.mark.asyncio
async def test_service_renews_without_relogin_or_login_notifications(rex_env, monkeypatch):
    now = [1000.0]
    rex_env.sessions.now = lambda: now[0]
    monkeypatch.setattr(service_module, "session_auto_renew", lambda: True, raising=False)
    token = await rex_env.sessions.issue(rex_env.binding, ttl_sec=60)
    now[0] = 1040.0
    assert await rex_env.service.authenticate("Bearer " + token) == rex_env.binding
    assert (await rex_env.kv.get_json(session_key(token)))["expires_at"] == 1100.0
    rex_env.login.assert_not_awaited()
    service_module.canonical.notify_mediahelp.assert_not_awaited()


@pytest.mark.asyncio
async def test_wrong_runtime_account_does_not_renew(rex_env):
    now = [1000.0]
    rex_env.sessions.now = lambda: now[0]
    token = await rex_env.sessions.issue(rex_env.binding, ttl_sec=60)
    now[0] = 1040.0
    rex_env.service.runtime_username = lambda: "another-user"
    with pytest.raises(HTTPException) as error:
        await rex_env.service.authenticate("Bearer " + token)
    assert error.value.status_code == 401
    assert (await rex_env.kv.get_json(session_key(token)))["expires_at"] == 1060.0


@pytest.mark.parametrize("value", [None, "false", 0, 1])
def test_invalid_renewal_policy_fails_explicitly(monkeypatch, value):
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(REX_SESSION_AUTO_RENEW=value))
    with pytest.raises(HTTPException) as error:
        auth.session_auto_renew()
    assert error.value.status_code == 503


@pytest.mark.asyncio
async def test_service_reads_disabled_renewal_dynamically_without_changing_deadline(rex_env, monkeypatch):
    now = [1000.0]
    rex_env.sessions.now = lambda: now[0]
    monkeypatch.setattr(service_module, "session_auto_renew", lambda: False)
    token = await rex_env.sessions.issue(rex_env.binding, ttl_sec=60)
    now[0] = 1040.0
    await rex_env.service.authenticate("Bearer " + token)
    assert (await rex_env.kv.get_json(session_key(token)))["expires_at"] == 1060.0
    monkeypatch.setattr(service_module, "session_auto_renew", lambda: True)
    monkeypatch.setattr(service_module, "session_ttl", lambda: 120)
    await rex_env.service.authenticate("Bearer " + token)
    assert (await rex_env.kv.get_json(session_key(token)))["expires_at"] == 1160.0
    rex_env.login.assert_not_awaited()
