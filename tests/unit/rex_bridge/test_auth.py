import asyncio
import hashlib
import hmac
import json
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import forward_bridge.config as forward_config
import rex_bridge.auth as auth
import rex_bridge.service as service_module
from core.cache import persist_cache
from core.storage.blob_store import AsyncMemoryKVStore, AsyncSQLiteKVStore
from rex_bridge.auth import RexBinding, RexSessions
from rex_bridge.main import build_rex_app
from rex_bridge.service import RexService


def session_key(token):
    return "rex:session:v1:" + hashlib.sha256(token.encode()).hexdigest()


@pytest.mark.asyncio
@pytest.mark.parametrize("initial_native", [False, True])
async def test_rex_lifespan_preserves_same_backend_sessions_and_starts_new_generation_after_cutover(tmp_path, monkeypatch, initial_native):
    path = tmp_path / "session-generations.db"
    monkeypatch.setattr(persist_cache, "_db_path", lambda: str(path))
    monkeypatch.setattr(persist_cache, "get_settings", lambda: SimpleNamespace(KV_CACHE_MAX_BYTES=8192))
    selected = initial_native
    monkeypatch.setattr(service_module, "native_selected", lambda: selected)
    original = (
        RexBinding("fixture", "native:example", backend="native", session_version="revision") if selected else RexBinding("fixture", "http://mediahelp.test")
    )

    def build():
        sessions = RexSessions(lambda: AsyncSQLiteKVStore(strict=True))
        return build_rex_app(service=RexService(sessions, binding=lambda: original, runtime_username=lambda: original.username))

    try:
        app = build()
        async with app.router.lifespan_context(app):
            token = await app.state.rex_service.sessions.issue(original, ttl_sec=60)
        persist_cache.close_cache_db()
        app = build()
        async with app.router.lifespan_context(app):
            assert await app.state.rex_service.authenticate("Bearer " + token) == original
        selected = not initial_native
        app = build()
        async with app.router.lifespan_context(app):
            pass
        persist_cache.close_cache_db()
        selected = initial_native
        app = build()
        async with app.router.lifespan_context(app):
            with pytest.raises(HTTPException) as prior:
                await app.state.rex_service.authenticate("Bearer " + token)
            assert prior.value.status_code == 401
            fresh = await app.state.rex_service.sessions.issue(original, ttl_sec=60)
            assert await app.state.rex_service.authenticate("Bearer " + fresh) == original
    finally:
        persist_cache.close_cache_db()


@pytest.mark.asyncio
async def test_rex_lifespan_retries_backend_activation_after_storage_recovers(monkeypatch):
    kv = AsyncMemoryKVStore()
    available = False
    read = kv.get_json

    async def read_when_available(key):
        if not available:
            raise OSError("fixture store unavailable")
        return await read(key)

    monkeypatch.setattr(kv, "get_json", read_when_available)
    monkeypatch.setattr(service_module, "native_selected", lambda: True)
    native = RexBinding("fixture", "native:example", backend="native", session_version="revision")
    services = [RexService(RexSessions(lambda: kv), binding=lambda: native) for _ in range(3)]
    app = build_rex_app(service=services[0])
    async with app.router.lifespan_context(app):
        with pytest.raises(HTTPException) as unavailable:
            await services[0].authenticate("Bearer " + "x" * 43)
        assert unavailable.value.status_code == 503
        available = True
        await asyncio.gather(*(service.start() for service in services))
        token = await services[0].sessions.issue(native, ttl_sec=60)
        assert await asyncio.gather(*(service.authenticate("Bearer " + token) for service in services)) == [native] * 3


@pytest.mark.asyncio
async def test_missing_previously_observed_generation_is_unavailable(monkeypatch):
    kv = AsyncMemoryKVStore()
    selected = True
    monkeypatch.setattr(service_module, "native_selected", lambda: selected)
    binding = RexBinding("fixture", "http://mediahelp.test")
    service = RexService(RexSessions(lambda: kv), binding=lambda: binding, runtime_username=lambda: binding.username)
    await service.start()
    selected = False
    await service.start()
    token = await service.sessions.issue(binding, ttl_sec=60)

    async def missing(_key):
        return None

    monkeypatch.setattr(kv, "get_json", missing)
    with pytest.raises(HTTPException) as unavailable:
        await service.authenticate("Bearer " + token)
    assert unavailable.value.status_code == 503


@pytest.mark.asyncio
async def test_random_session_shared_store_expiry_and_no_plaintext_token():
    kv = AsyncMemoryKVStore()
    now = [1000.0]
    first = RexSessions(lambda: kv, now=lambda: now[0])
    second = RexSessions(lambda: kv, now=lambda: now[0])
    binding = RexBinding("sample-user", "http://mediahelp.test")

    token = await first.issue(binding, ttl_sec=60)
    other = await first.issue(binding, ttl_sec=60)

    assert token != other and len(token) == 43
    assert await second.authenticate(token, binding) == binding
    saved = await kv.get_json(session_key(token))
    assert saved == {
        "version": 2,
        "username": binding.username,
        "base": binding.base,
        "expires_at": 1060.0,
        "credential_tag": hmac.new(token.encode(), binding.password.encode(), hashlib.sha256).hexdigest(),
    }
    assert token not in json.dumps(saved)
    assert await kv.get_json(token) is None
    now[0] = 1060.0
    with pytest.raises(HTTPException) as exc:
        await second.authenticate(token, binding)
    assert exc.value.status_code == 401
    assert exc.value.headers == {"WWW-Authenticate": "Bearer"}


@pytest.mark.asyncio
async def test_session_cannot_move_to_another_account_or_service():
    kv = AsyncMemoryKVStore()
    sessions = RexSessions(lambda: kv)
    original = RexBinding("sample-user", "http://mediahelp.test")
    token = await sessions.issue(original, ttl_sec=60)

    for binding in (RexBinding("another-user", original.base), RexBinding(original.username, "http://other.test")):
        with pytest.raises(HTTPException) as exc:
            await sessions.authenticate(token, binding)
        assert exc.value.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("token", ["forward-mediahelp-bridge", "", "a" * 42, "a" * 44, "/" * 43])
async def test_invalid_and_forward_placeholder_tokens_are_not_sessions(token):
    sessions = RexSessions(lambda: AsyncMemoryKVStore())
    with pytest.raises(HTTPException) as exc:
        await sessions.authenticate(token, RexBinding("sample-user", "http://mediahelp.test"))
    assert exc.value.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("ttl", [None, True, 0, -1, 365 * 86400 + 1, 60.0])
async def test_issue_rejects_invalid_ttl_before_creating_session(ttl):
    kv = AsyncMemoryKVStore()
    sessions = RexSessions(lambda: kv)
    with pytest.raises(HTTPException) as exc:
        await sessions.issue(RexBinding("sample-user", "http://mediahelp.test"), ttl_sec=ttl)
    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_kv_write_error_is_503_without_returning_new_session():
    class BrokenKV(AsyncMemoryKVStore):
        async def set_json(self, key, value, *, ttl_sec=None):
            raise OSError("test storage unavailable")

    sessions = RexSessions(lambda: BrokenKV())
    with pytest.raises(HTTPException) as exc:
        await sessions.issue(RexBinding("sample-user", "http://mediahelp.test"), ttl_sec=60)
    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_kv_read_error_is_503():
    class BrokenKV(AsyncMemoryKVStore):
        async def get_json(self, key):
            raise OSError("test storage unavailable")

    sessions = RexSessions(lambda: BrokenKV())
    with pytest.raises(HTTPException) as exc:
        await sessions.authenticate("a" * 43, RexBinding("sample-user", "http://mediahelp.test"))
    assert exc.value.status_code == 503


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["issue", "authenticate"])
async def test_kv_provider_error_is_503(operation):
    def unavailable_store():
        raise OSError("test provider unavailable")

    sessions = RexSessions(unavailable_store)
    binding = RexBinding("sample-user", "http://mediahelp.test")
    with pytest.raises(HTTPException) as exc:
        if operation == "issue":
            await sessions.issue(binding, ttl_sec=60)
        else:
            await sessions.authenticate("a" * 43, binding)
    assert exc.value.status_code == 503


@pytest.mark.asyncio
@pytest.mark.parametrize("record", [None, [], "bad", {"version": True}, {"version": 2}])
async def test_missing_and_corrupt_record_is_unauthorized(record):
    kv = AsyncMemoryKVStore()
    token = "a" * 43
    await kv.set_json(session_key(token), record)
    sessions = RexSessions(lambda: kv)
    with pytest.raises(HTTPException) as exc:
        await sessions.authenticate(token, RexBinding("sample-user", "http://mediahelp.test"))
    assert exc.value.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("expires", [None, True, "never", 999.0, 1000.0, float("inf"), float("nan"), 10**400])
async def test_invalid_expiry_is_unauthorized_instead_of_server_error(expires):
    kv = AsyncMemoryKVStore()
    binding = RexBinding("sample-user", "http://mediahelp.test")
    sessions = RexSessions(lambda: kv, now=lambda: 1000.0)
    token = await sessions.issue(binding, ttl_sec=60)
    record = await kv.get_json(session_key(token))
    record["expires_at"] = expires
    await kv.set_json(session_key(token), record)
    with pytest.raises(HTTPException) as exc:
        await sessions.authenticate(token, binding)
    assert exc.value.status_code == 401


def test_binding_normalizes_origin_preserves_path_case_and_hides_password(monkeypatch):
    monkeypatch.setattr(
        auth,
        "get_settings",
        lambda: SimpleNamespace(
            MEDIAHELP_LOGIN_USERNAME=" sample-user ",
            MEDIAHELP_LOGIN_PASSWORD=" synthetic-password ",
        ),
    )
    monkeypatch.setattr(auth, "get_mediahelp_base", lambda: "HTTP://MediaHelp.Test:18001/Root/Path/")
    binding = auth.current_binding()
    assert binding == RexBinding("sample-user", "http://mediahelp.test:18001/Root/Path", password="synthetic-password")
    assert "synthetic-password" not in repr(binding)


@pytest.mark.parametrize("username", [None, "", "   "])
def test_missing_configured_username_is_503(monkeypatch, username):
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(MEDIAHELP_LOGIN_USERNAME=username))
    monkeypatch.setattr(auth, "get_mediahelp_base", lambda: "http://mediahelp.test")
    with pytest.raises(HTTPException) as exc:
        auth.current_binding()
    assert exc.value.status_code == 503


@pytest.mark.parametrize(
    "base",
    [
        "",
        "file:///tmp/test",
        "http:///missing-host",
        "http://user:pass@mediahelp.test",
        "http://@mediahelp.test",
        "http://:pass@mediahelp.test",
        "http://mediahelp.test?x=1",
        "http://mediahelp.test#fragment",
        "http://mediahelp.test:bad",
        "http://[bad-ipv6",
    ],
)
def test_missing_or_unsafe_upstream_binding_is_503(monkeypatch, base):
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(MEDIAHELP_LOGIN_USERNAME="sample-user"))
    monkeypatch.setattr(auth, "get_mediahelp_base", lambda: base)
    with pytest.raises(HTTPException) as exc:
        auth.current_binding()
    assert exc.value.status_code == 503


@pytest.mark.parametrize("ttl", [1, 60, 86400, 86401, 29 * 86400])
def test_upstream_ttl_does_not_change_rex_session_policy(monkeypatch, ttl):
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(FORWARD_BRIDGE_TOKEN_TTL=ttl))
    assert auth.session_ttl() == 30 * 86400


@pytest.mark.parametrize("raw", [0, "", None])
def test_upstream_helper_empty_ttl_retains_existing_default_semantics(monkeypatch, raw):
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: SimpleNamespace(FORWARD_BRIDGE_TOKEN_TTL=raw))
    assert forward_config.get_mediahelp_token_ttl() == 29 * 86400


@pytest.mark.parametrize("username, expected", [(None, ""), (" sample-user ", "sample-user")])
def test_active_username_reads_runtime_without_bootstrapping_disk(monkeypatch, username, expected):
    class RuntimeState:
        login_username = username

        def ensure_initialized(self):
            pytest.fail("active_username must not initialize persisted credentials")

    monkeypatch.setattr(auth, "get_mediahelp_state", lambda: RuntimeState())
    assert auth.active_username() == expected


@pytest.mark.parametrize("backend", ["sqlite", "", None])
def test_sqlite_to_memory_fallback_is_not_silent(monkeypatch, backend):
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(KV_STORE_BACKEND=backend))
    monkeypatch.setattr(auth, "get_kv_store_async", lambda: AsyncMemoryKVStore())
    with pytest.raises(HTTPException) as exc:
        auth.default_store()
    assert exc.value.status_code == 503


def test_explicit_memory_backend_is_allowed(monkeypatch):
    kv = AsyncMemoryKVStore()
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(KV_STORE_BACKEND=" MEMORY "))
    monkeypatch.setattr(auth, "get_kv_store_async", lambda: kv)
    assert auth.default_store() is kv


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["issue", "authenticate"])
async def test_default_sqlite_session_failure_is_503(monkeypatch, operation):
    def unavailable_pool():
        raise sqlite3.OperationalError("test SQLite unavailable")

    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(KV_STORE_BACKEND="sqlite"))
    monkeypatch.setattr(auth, "get_kv_store_async", AsyncSQLiteKVStore)
    monkeypatch.setattr(persist_cache, "_get_pool", unavailable_pool)
    sessions = RexSessions()
    binding = RexBinding("sample-user", "http://mediahelp.test")

    with pytest.raises(HTTPException) as exc:
        if operation == "issue":
            await sessions.issue(binding, ttl_sec=60)
        else:
            await sessions.authenticate("a" * 43, binding)

    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_sqlite_session_is_shared_expiring_and_stores_only_hashed_bearer(tmp_path, monkeypatch):
    db_path = tmp_path / "rex-sessions.db"
    now = [1_700_000_000.0]
    monkeypatch.setattr(persist_cache, "_db_path", lambda: str(db_path))
    monkeypatch.setattr(persist_cache, "get_settings", lambda: SimpleNamespace(KV_CACHE_MAX_BYTES=8192))
    monkeypatch.setattr(persist_cache.time, "time", lambda: now[0])
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(KV_STORE_BACKEND="sqlite"))
    monkeypatch.setattr(auth, "get_kv_store_async", AsyncSQLiteKVStore)
    first = RexSessions(now=lambda: now[0])
    second = RexSessions(now=lambda: now[0])
    binding = RexBinding("sample-user", "http://mediahelp.test")

    try:
        token = await first.issue(binding, ttl_sec=60)
        assert await second.authenticate(token, binding) == binding
        with sqlite3.connect(db_path) as conn:
            records = conn.execute("SELECT k, v, exp_ts FROM kv_cache").fetchall()
        assert len(records) == 1
        key, value, expires = records[0]
        assert key == session_key(token)
        assert json.loads(value) == {
            "version": 2,
            "username": binding.username,
            "base": binding.base,
            "expires_at": now[0] + 60,
            "credential_tag": hmac.new(token.encode(), binding.password.encode(), hashlib.sha256).hexdigest(),
        }
        assert expires == now[0] + 60
        assert token not in key + value
        now[0] += 60
        with pytest.raises(HTTPException) as exc:
            await second.authenticate(token, binding)
        assert exc.value.status_code == 401
    finally:
        persist_cache.close_cache_db()


@pytest.mark.asyncio
@pytest.mark.parametrize("record", [None, "not-json", '{"version": true}', '{"version": 2}'])
async def test_sqlite_missing_or_corrupt_session_is_401(tmp_path, monkeypatch, record):
    db_path = tmp_path / "invalid-rex-sessions.db"
    monkeypatch.setattr(persist_cache, "_db_path", lambda: str(db_path))
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(KV_STORE_BACKEND="sqlite"))
    monkeypatch.setattr(auth, "get_kv_store_async", AsyncSQLiteKVStore)
    sessions = RexSessions()
    token = "a" * 43

    try:
        if record is not None:
            await AsyncSQLiteKVStore().set_json(session_key(token), {})
            with sqlite3.connect(db_path) as conn:
                conn.execute("UPDATE kv_cache SET v=? WHERE k=?", (record, session_key(token)))
        with pytest.raises(HTTPException) as exc:
            await sessions.authenticate(token, RexBinding("sample-user", "http://mediahelp.test"))
        assert exc.value.status_code == 401
    finally:
        persist_cache.close_cache_db()


@pytest.mark.asyncio
@pytest.mark.parametrize("tag", [None, "", "g" * 64, "0" * 64, True, 123])
async def test_missing_malformed_or_wrong_credential_tag_is_unauthorized(tag):
    kv = AsyncMemoryKVStore()
    binding = RexBinding("sample-user", "http://mediahelp.test", password="synthetic-password")
    sessions = RexSessions(lambda: kv, now=lambda: 1000.0)
    token = await sessions.issue(binding, ttl_sec=60)
    record = await kv.get_json(session_key(token))
    record["credential_tag"] = tag
    await kv.set_json(session_key(token), record)
    with pytest.raises(HTTPException) as error:
        await sessions.authenticate(token, binding, renew_ttl_sec=60)
    assert error.value.status_code == 401
    assert await kv.get_json(session_key(token)) == record
