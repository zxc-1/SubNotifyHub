"""Exercise legacy protocol shapes while using native durable subscriptions."""

import json
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from application.usecases.media_workflows.native_subscription_backend import NativeSubscriptionBackend
from application.usecases.subscription_entrypoints import clear_native_subscription_backend, set_native_subscription_backend
from core.admin_auth import hash_password, save_admin_credentials
from core.storage.blob_store import AsyncMemoryKVStore
from integrations.media_workflows.credentials import credential_ref
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive


@pytest_asyncio.fixture
async def native_env(tmp_path, monkeypatch):
    from application.usecases.media_workflows.library import LibraryCommands
    from application.usecases.media_workflows.subscriptions import SubscriptionUsecase
    from services.media_workflows.stores.config import ConfigStore
    from services.media_workflows.stores.idempotency import IdempotencyStore
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.library import LibraryStore
    from services.media_workflows.stores.outbox import OutboxStore
    from services.media_workflows.stores.schedules import ScheduleStore
    from services.media_workflows.stores.secrets import SecretsStore
    from services.media_workflows.stores.subscriptions import SubscriptionStore

    path = tmp_path / "native.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    values = SimpleNamespace(
        MEDIA_SUBSCRIPTION_BACKEND="native",
        MEDIA_WORKFLOWS_ENABLED=True,
        ADMIN_USERNAME="local",
        ADMIN_PASSWORD_FILE=str(tmp_path / "admin.json"),
        ADMIN_SESSION_SECRET="fixture",
        FORWARD_BRIDGE_ENABLED=True,
        FORWARD_BRIDGE_TOKEN="fixture-forward",
        FORWARD_BRIDGE_ALLOW_NO_TOKEN=False,
        MEDIAHELP_BASE="",
        MEDIAHELP_TOKEN="",
    )
    monkeypatch.setattr("ports.settings_provider._PROVIDER_SINGLETON", lambda: values)
    monkeypatch.setattr("forward_bridge.config._cur_settings", lambda: values)
    save_admin_credentials("local", hash_password("fixture-password"), settings=values, must_change_password=False)
    try:
        await db.execute(
            "INSERT INTO mw_bindings VALUES ('b','pan115','fixture-principal',?,1,'verified',1,1)",
            (credential_ref("fixture-cookie"),),
        )
        await db.execute(
            """UPDATE mw_config_versions SET payload_json=json_set(payload_json,'$.search.sources',json(?),'$.search.pansou.base_url',?)
               WHERE revision=1""",
            (json.dumps([{"id": "pansou", "enabled": True}]), "https://search.example.test"),
        )
        jobs = JobStore(db)
        library = LibraryStore(db, jobs)
        commands = SubscriptionUsecase(
            db,
            SubscriptionStore(db),
            jobs,
            IdempotencyStore(db, vault),
            ScheduleStore(db),
            SecretsStore(db, vault),
            FakeDrive(),
            outbox=OutboxStore(db),
            job_available=lambda _: True,
            source_available=lambda source: source in {"manual", "pansou"},
        )
        runtime = SimpleNamespace(
            ready=True,
            backend_instance_id=await ConfigStore(db).backend_identity(),
            library=library,
            library_commands=LibraryCommands(library, commands.drive, jobs, commands.requests),
            subscription_commands=commands,
            require_ready=lambda: None,
        )
        backend = NativeSubscriptionBackend(runtime)
        set_native_subscription_backend(backend)
        yield db, backend, values
    finally:
        if "backend" in locals():
            clear_native_subscription_backend(backend)
        await db.close()


@pytest.fixture
def prohibit_mediahelp(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Native entry point reached a MediaHelp operation")

    return forbidden


@pytest.mark.asyncio
async def test_forward_and_rex_use_local_sessions_and_the_same_native_definition(native_env, prohibit_mediahelp, monkeypatch):
    from forward_bridge.routes_auth import auth_router
    from forward_bridge.routes_subscription import subscription_router
    from rex_bridge.auth import RexSessions
    from rex_bridge.routes import register_error_handlers
    from rex_bridge.routes import router as rex_router
    from rex_bridge.service import RexService

    mediahelp_operations = (
        "request_mediahelp_login",
        "save_mediahelp_login",
        "persist_mediahelp_token_to_env",
        "refresh_sub_cache",
        "notify_mediahelp",
        "get_sub_entry",
    )
    for name in mediahelp_operations:
        monkeypatch.setattr(f"forward_bridge.routes.{name}", prohibit_mediahelp)
    db, _, values = native_env
    values.ENABLE_SEASON_FILTER = True
    bridge = FastAPI()
    bridge.include_router(auth_router)
    bridge.include_router(subscription_router)
    kv = AsyncMemoryKVStore()
    rex = FastAPI()
    rex.state.rex_service = RexService(RexSessions(lambda: kv), runtime_username=prohibit_mediahelp)
    rex.include_router(rex_router)
    register_error_handlers(rex)
    host = "http://bridge.test"
    credentials = {"username": "local", "password": "fixture-password"}
    forward_headers = {"X-Forward-Token": "fixture-forward"}
    async with (
        httpx.AsyncClient(transport=httpx.ASGITransport(app=bridge), base_url=host) as forward,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=rex), base_url=host) as client,
    ):
        assert (await forward.post("/api/v1/login/access-token", data=credentials)).status_code == 401
        login = await forward.post("/api/v1/login/access-token", data=credentials, headers=forward_headers)
        assert login.status_code == 200 and login.json()["access_token"] == "forward-native-bridge"
        created = await forward.post("/api/v1/subscribe/", headers=forward_headers, json={"tmdbid": "32", "type": "tv", "name": "Fixture TV", "season": 0})
        assert created.status_code == 200, created.text
        subscription_id = created.json()["data"]["uuid"]
        assert created.json()["data"]["status"] == "accepted"
        rex_login = await client.post("/api/v1/login/access-token", data=credentials)
        assert rex_login.status_code == 200
        authorization = {"Authorization": "Bearer " + rex_login.json()["access_token"]}
        assert (await client.get("/api/v1/subscribe/user/foreign", headers=authorization)).status_code == 403
        item = await client.get("/api/v1/subscribe/media/tmdb:32", params={"season": 0}, headers=authorization)
        assert item.status_code == 200 and item.json()["data"]["tmdbid"] == 32
        extended = await client.post("/api/v1/subscribe", headers=authorization, json={"tmdbid": "32", "type": "电视剧", "name": "Fixture TV", "season": 1})
        assert extended.status_code == 200
        listing = await forward.get("/api/v1/subscribe/user/local", headers=forward_headers)
        assert [item["selected_seasons"] for item in listing.json()["data"]["items"]] == [[0, 1]]
        removed = await client.delete("/api/v1/subscribe/media/tmdb:32", params={"season": 0}, headers=authorization)
        assert removed.status_code == 200
        listing = await forward.get("/api/v1/subscribe/user/local", headers=forward_headers)
        assert [item["selected_seasons"] for item in listing.json()["data"]["items"]] == [[1]]
        save_admin_credentials("local", hash_password("changed-fixture"), settings=values, must_change_password=False)
        assert (await client.get("/api/v1/subscribe/user/local", headers=authorization)).status_code == 401
    evidence = await db.fetchone("SELECT owner_key,created_origin FROM mw_subscriptions WHERE subscription_id=?", (subscription_id,))
    assert tuple(evidence) == ("library:default", "forward")
    events = await db.fetchall("SELECT DISTINCT actor_key FROM mw_job_events WHERE event_type='subscription.updated'")
    assert {"forward:bridge", "rex:local"}.issubset({row[0] for row in events})


@pytest.mark.asyncio
async def test_forward_search_preferences_survive_http_decode_and_report_removed_sources(native_env):
    from application.usecases.subscription_entrypoints import library_actor
    from forward_bridge.routes_subscription import subscription_router

    _, backend, _ = native_env
    app = FastAPI()
    app.include_router(subscription_router)
    payload = {"tmdbid": "41", "type": "movie", "name": "Movie", "search_keywords": "First, Second, First", "search_sources": "NullBr,pansou,other"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://bridge.test", headers={"X-Forward-Token": "fixture-forward"}
    ) as client:
        result = await client.post("/api/v1/subscribe/", json=payload)
        assert result.status_code == 200, result.text
        receipt = result.json()["data"]
        row = await backend.get(library_actor("forward", "bridge"), receipt["uuid"])
        assert row["policy"]["search_keywords"] == ["First", "Second"]
        assert row["policy"]["search_sources"] == ["pansou"]
        assert [w["code"] for w in receipt["warnings"]] == ["SOURCE_REMOVED", "SEARCH_SOURCE_UNSUPPORTED", "STRM_MAPPING_NOT_FOUND"]
        assert row["policy"]["enable_rapid"] is False
        excessive = await client.post("/api/v1/subscribe/", json={**payload, "tmdbid": "42", "search_keywords": "1,2,3,4,5,6"})
        assert excessive.status_code == 422
        unavailable = await client.post("/api/v1/subscribe/", json={**payload, "tmdbid": "43", "search_sources": "nullbr,another"})
        assert unavailable.json()["code"] == "SEARCH_NOT_CONFIGURED"
        assert [w["code"] for w in unavailable.json()["data"]["warnings"]] == ["SOURCE_REMOVED", "SEARCH_SOURCE_UNSUPPORTED", "STRM_MAPPING_NOT_FOUND"]


@pytest.mark.asyncio
async def test_native_directory_selection_persists_per_binding_and_applies_to_new_subscriptions(native_env):
    from application.usecases.subscription_entrypoints import library_actor, subscription_payload
    from domain.media_workflows.errors import MediaWorkflowError
    from domain.media_workflows.library import CloudEntry
    from domain.media_workflows.models import MediaActor

    db, backend, _ = native_env
    actor = library_actor("tg", "7")
    drive = backend._runtime.library_commands.drive
    drive.add(CloudEntry("b", "42", "0", "Series", True, 0, None, None, None))
    drive.add(CloudEntry("b", "43", "0", "Film.mkv", False, 100, None, None, None))
    initial = await backend.directory_defaults(actor)
    assert initial == {"binding_id": "b", "root_id": "0", "revision": 1}
    page = await backend.directory_page(actor, "b", "0", None, 2)
    assert [(entry["file_id"], entry["name"]) for entry in page["items"]] == [("42", "Series")]
    for who, binding_id, root_id, code in (
        (MediaActor("tg:outsider", False, frozenset()), "b", "42", "NOT_FOUND"),
        (actor, "another-account", "42", "ACCOUNT_IDENTITY_CHANGED"),
        (actor, "b", "43", "VALIDATION_ERROR"),
        (actor, "b", "gone", "NOT_FOUND"),
    ):
        with pytest.raises(MediaWorkflowError) as invalid:
            await backend.set_default_directory(who, binding_id, root_id, 1, "rejected")
        assert invalid.value.code == code
    saved = await backend.set_default_directory(actor, "b", "42", 1, "pick")
    assert saved == {"binding_id": "b", "root_id": "42", "revision": 2}
    assert await backend.set_default_directory(actor, "b", "42", 1, "pick") == saved
    with pytest.raises(MediaWorkflowError) as stale:
        await backend.set_default_directory(actor, "b", "0", 1, "stale")
    assert stale.value.code == "REVISION_CONFLICT"
    assert await NativeSubscriptionBackend(backend._runtime).directory_defaults(actor) == saved
    row = await backend.ensure(actor, subscription_payload(8, "Fixture", "tv", 1, run_immediately=False), "with-dir")
    assert row["subscription"]["target"] == {"binding_id": "b", "root_id": "42"}
    assert (await db.fetchone("SELECT created_by FROM mw_config_versions WHERE revision=2"))[0] == actor.key
    await db.execute("UPDATE mw_bindings SET state='retired' WHERE binding_id='b'")
    await db.execute("INSERT INTO mw_bindings VALUES ('new','pan115','fixture-2',?,1,'verified',2,2)", (credential_ref("other-fixture"),))
    with pytest.raises(MediaWorkflowError) as changed:
        await backend.default_target()
    assert changed.value.code == "ACCOUNT_IDENTITY_CHANGED"
    assert await backend.directory_defaults(actor) == {"binding_id": "new", "root_id": "0", "revision": 2}
    assert (await backend.set_default_directory(actor, "new", "0", 2, "new-account"))["root_id"] == "0"


@pytest.mark.asyncio
async def test_native_compatibility_commands_resolve_only_unambiguous_imported_ids(native_env):
    from application.usecases.subscription_entrypoints import library_actor, subscription_payload
    from domain.media_workflows.errors import MediaWorkflowError
    from domain.media_workflows.models import MediaActor

    db, backend, _ = native_env
    actor = library_actor("tg", "7")
    local = (await backend.ensure(actor, subscription_payload(33, "TV", "tv", 1, run_immediately=False), "create"))["subscription_id"]
    other = (await backend.ensure(actor, subscription_payload(34, "Film", "movie", None, run_immediately=False), "other"))["subscription_id"]
    insert = "INSERT INTO mw_legacy_links (source_instance_id,entity_kind,external_id,local_id,payload_digest,imported_at_ms) VALUES (?,'subscription',?,?,?,1)"
    await db.execute(insert, ("old-a", "imported-tv", local, "digest"))
    await db.execute(insert, ("old-a", "overlap", local, "digest"))
    await db.execute(insert, ("old-b", "overlap", other, "digest"))
    for who, ident, expected in (
        (actor, "missing", "NOT_FOUND"),
        (actor, "overlap", "SUBSCRIPTION_AMBIGUOUS"),
        (MediaActor("tg:outsider", False, frozenset()), "imported-tv", "NOT_FOUND"),
    ):
        with pytest.raises(MediaWorkflowError) as rejected:
            await backend.add_source(who, ident, 1, "magnet:?xt=urn:btih:" + "c" * 40, None, "no-write")
        assert rejected.value.code == expected
    assert (await backend.get(actor, "imported-tv"))["subscription_id"] == local
    await backend.add_source(actor, "imported-tv", 1, "magnet:?xt=urn:btih:" + "a" * 40, None, "source")
    after = await backend.get(actor, local)
    assert after["revision"] == 2
    await backend.pause(actor, "imported-tv", after["revision"], "pause")
    assert (await backend.get(actor, local))["lifecycle"] == "paused"
    with pytest.raises(MediaWorkflowError) as canonical:
        await backend._runtime.subscription_commands.get(actor, "imported-tv")
    assert canonical.value.code == "NOT_FOUND"
    assert (await db.fetchone("SELECT COUNT(*) FROM mw_subscriptions"))[0] == 2


@pytest.mark.asyncio
async def test_ensure_replays_original_request_after_target_and_telegram_readiness_change(native_env, monkeypatch):
    from application.usecases.subscription_entrypoints import library_actor, subscription_payload
    from domain.media_workflows.errors import MediaWorkflowError
    from domain.media_workflows.library import CloudEntry

    db, backend, _ = native_env
    actor = library_actor("tg", "7")
    payload = {**subscription_payload(90, "Fixture", "tv", 0, run_immediately=False), "policy": {"search_sources": "tg,pansou,nullbr"}}
    seen = []

    async def caps():
        seen.append("caps")
        return {"search_sources": {"tg_public": {"available": True}}}

    monkeypatch.setattr(backend, "capabilities", caps)
    original = await backend.ensure(actor, payload, "same")
    assert len(seen) == 1
    backend._runtime.library_commands.drive.add(CloudEntry("b", "2", "0", "Next", True, 0, None, None, None))
    await backend.set_default_directory(actor, "b", "2", 1, "changed-dir")
    await db.execute("UPDATE mw_bindings SET state='unavailable' WHERE binding_id='b'")
    assert await backend.ensure(actor, payload, "same") == original
    assert len(seen) == 1
    with pytest.raises(MediaWorkflowError) as conflict:
        await backend.ensure(actor, {**payload, "title": "Other"}, "same")
    assert conflict.value.code == "IDEMPOTENCY_CONFLICT"
    assert (await db.fetchone("SELECT count(*) FROM mw_subscriptions"))[0] == 1


@pytest.mark.asyncio
async def test_old_normalized_ensure_receipt_replays_when_implicit_target_is_no_longer_available(native_env):
    from application.usecases.subscription_entrypoints import entry_context, library_actor, subscription_payload
    from domain.media_workflows.errors import MediaWorkflowError

    db, backend, _ = native_env
    actor = library_actor("tg", "8")
    payload = subscription_payload(91, "Existing", "tv", 1, run_immediately=False)
    explicit = {**payload, "target": {"binding_id": "b", "root_id": "0"}, "policy": {"search_sources": ["pansou"], "search_keywords": ["one", "two"]}}
    existing = await backend._runtime.subscription_commands.ensure(
        actor, explicit, "pre-upgrade", context=entry_context(actor, "tg", backend.backend_instance_id)
    )
    await db.execute("UPDATE mw_bindings SET state='unavailable' WHERE binding_id='b'")
    raw = {**payload, "policy": {"search_sources": "nullbr,pansou", "search_keywords": "one,two"}}
    receipt = await backend.ensure(actor, raw, "pre-upgrade")
    assert receipt["subscription_id"] == existing["subscription"]["subscription_id"]
    with pytest.raises(MediaWorkflowError) as invalid:
        await backend.ensure(actor, {**raw, "title": "Different"}, "pre-upgrade")
    assert invalid.value.code == "IDEMPOTENCY_CONFLICT"


@pytest.mark.asyncio
async def test_target_binding_retired_after_stat_cannot_accept_a_new_subscription(native_env, monkeypatch):
    from application.usecases.subscription_entrypoints import library_actor, subscription_payload
    from domain.media_workflows.errors import MediaWorkflowError

    db, backend, _ = native_env
    drive = backend._runtime.library_commands.drive
    stat = drive.stat

    async def retire_before_commit(binding_id, root_id):
        root = await stat(binding_id, root_id)
        await db.execute("UPDATE mw_bindings SET state='retired' WHERE binding_id=?", (binding_id,))
        return root

    monkeypatch.setattr(drive, "stat", retire_before_commit)
    with pytest.raises(MediaWorkflowError) as error:
        await backend.ensure(library_actor("tg", "7"), subscription_payload(92, "Race", "movie", None), "retired")
    assert error.value.code == "ACCOUNT_IDENTITY_CHANGED"
    assert (await db.fetchone("SELECT COUNT(*) FROM mw_subscriptions"))[0] == 0
    assert (await db.fetchone("SELECT COUNT(*) FROM mw_jobs"))[0] == 0


@pytest.mark.asyncio
async def test_forward_all_regular_seasons_does_not_imply_specials_and_can_remove_only_s00(native_env):
    from application.usecases.subscription_entrypoints import library_actor, subscription_payload
    from forward_bridge.routes_subscription import subscription_router

    _, backend, _ = native_env
    actor = library_actor("forward", "bridge")
    sub = (await backend.ensure(actor, subscription_payload(93, "Seasons", "tv", None, run_immediately=False), "all-regular"))["subscription"]
    app = FastAPI()
    app.include_router(subscription_router)
    path = "/api/v1/subscribe/media/tmdb:93"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", headers={"X-Forward-Token": "fixture-forward"}) as client:
        for season, subscribed in [(0, False), (1, True)]:
            assert (await client.get(path, params={"season": season})).json()["data"]["subscribed"] is subscribed
        await backend.update_selection(actor, sub["subscription_id"], sub["revision"], {"mode": "all", "include_specials": True}, "specials")
        assert (await client.get(path, params={"season": 0})).json()["data"]["subscribed"] is True
        assert (await client.delete(path, params={"season": 0})).status_code == 200
        final = await backend.get(actor, sub["subscription_id"])
        assert final["selection"] == {"mode": "all", "seasons": [], "include_specials": False}
        assert final["lifecycle"] == "active"


@pytest.mark.asyncio
async def test_forward_and_rex_login_share_native_failure_window_and_initial_password_guard(native_env, monkeypatch):
    from forward_bridge.login_guard import reset_login_guard
    from forward_bridge.native_auth import NativeBridgeAuth
    from forward_bridge.routes_auth import auth_router
    from rex_bridge.auth import RexSessions
    from rex_bridge.routes import register_error_handlers
    from rex_bridge.routes import router as rex_router
    from rex_bridge.service import RexService

    _, _, settings = native_env
    now = 10
    # 原生登录和走 MediaHelp 的测试登录共用 forward_bridge.login_guard：同一来源 IP 10 分钟内失败 5 次就锁
    reset_login_guard(clock=lambda: now, scheduler=lambda _delay, _callback: True)
    auth = NativeBridgeAuth()
    monkeypatch.setattr("forward_bridge.native_auth.native_bridge_auth", auth)
    monkeypatch.setattr("rex_bridge.service.native_bridge_auth", auth)
    forward, rex = FastAPI(), FastAPI()
    forward.include_router(auth_router)
    rex.include_router(rex_router)
    kv = AsyncMemoryKVStore()
    sessions = RexSessions(lambda: kv)

    async def forbid_issue(*args, **kwargs):
        pytest.fail("rejected login issued a Rex session")

    monkeypatch.setattr(sessions, "issue", forbid_issue)
    rex.state.rex_service = RexService(sessions)
    register_error_handlers(rex)
    path = "/api/v1/login/access-token"
    valid = {"username": "local", "password": "fixture-password"}
    async with (
        httpx.AsyncClient(transport=httpx.ASGITransport(app=forward), base_url="http://forward.test", headers={"X-Forward-Token": "fixture-forward"}) as f,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=rex), base_url="http://rex.test") as r,
    ):
        for client in (f, r, f, r, f):
            assert (await client.post(path, data={**valid, "password": "wrong"})).status_code == 401
        for client in (f, r):
            limited = await client.post(path, data=valid)
            assert limited.status_code == 429 and limited.headers["retry-after"] == "600", limited.text
        assert (limited.json()["success"], limited.json()["code"]) == (False, "LOGIN_RATE_LIMITED")
        forward_limited = await f.post(path, data=valid)
        assert (forward_limited.status_code, forward_limited.json()["code"]) == (429, "LOGIN_RATE_LIMITED")
        now += 601
        save_admin_credentials("local", hash_password("fixture-password"), settings=settings, must_change_password=True)
        for client in (f, r):
            denied = await client.post(path, data=valid)
            assert denied.status_code == 403 and "access_token" not in denied.json()


@pytest.mark.asyncio
async def test_native_forward_login_behind_a_trusted_proxy_counts_failures_per_forwarded_client(native_env, monkeypatch):
    """部署在可信反向代理后面时，原生登录按 X-Forwarded-For 里的客户端 IP 计数：一个人输错锁不住别人。"""
    from forward_bridge.login_guard import reset_login_guard
    from forward_bridge.native_auth import NativeBridgeAuth
    from forward_bridge.routes_auth import auth_router

    _, _, settings = native_env
    monkeypatch.setattr(settings, "WEBHOOK_TRUST_PROXY_HEADERS", True, raising=False)
    monkeypatch.setattr(settings, "WEBHOOK_TRUSTED_PROXY_IPS", ["127.0.0.1"], raising=False)
    # 来源 IP 由 core.webhook_security.get_remote_ip 解析，它读 settings.runtime 的设置
    monkeypatch.setattr("core.webhook_security.get_settings", lambda: settings)
    reset_login_guard(clock=lambda: 10.0, scheduler=lambda _delay, _callback: True)
    monkeypatch.setattr("forward_bridge.native_auth.native_bridge_auth", NativeBridgeAuth())
    forward = FastAPI()
    forward.include_router(auth_router)
    path = "/api/v1/login/access-token"
    valid = {"username": "local", "password": "fixture-password"}
    transport = httpx.ASGITransport(app=forward, client=("127.0.0.1", 40000))
    async with httpx.AsyncClient(transport=transport, base_url="http://forward.test", headers={"X-Forward-Token": "fixture-forward"}) as client:
        guessing = {"X-Forwarded-For": "203.0.113.5"}
        for _ in range(5):
            assert (await client.post(path, data={**valid, "password": "wrong"}, headers=guessing)).status_code == 401
        assert (await client.post(path, data=valid, headers=guessing)).status_code == 429
        other = await client.post(path, data=valid, headers={"X-Forwarded-For": "203.0.113.6"})
        assert other.status_code == 200 and other.json()["ok"] is True
