"""Native HTTP routes, persistent stores and the production job registry together."""

import httpx
import pytest

from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app
from tests.unit.test_hotlist_pending_reliability import env as hotlist_env  # noqa: F401


@pytest.mark.asyncio
async def test_native_http_search_subscription_and_account_status(tmp_path, monkeypatch):
    from application.usecases.subscription_entrypoints import get_native_subscription_backend

    def forbidden(*args, **kwargs):
        pytest.fail("A native operation attempted a MediaHelp request")

    monkeypatch.setattr("forward_bridge.http_client.get_client", forbidden)
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    runtime = app.state.media_workflows
    runtime.backend = runtime.settings.MEDIA_SUBSCRIPTION_BACKEND = "native"
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://media.test") as client:
        capabilities = (await client.get("/api/media/capabilities")).json()["data"]
        assert capabilities["search_sources"]["manual"]["available"] is True
        assert capabilities["search_sources"]["tg_private"]["available"] is False
        assert await get_native_subscription_backend().capabilities() == capabilities
        assert "resource.unlock" in runtime.registry.control_kinds
        assert get_native_subscription_backend().manual_resources is runtime.manual_resources
        for endpoint in ("search/sources", "subscriptions", "subscription-defaults", "search/re0/account", "task-center/media"):
            response = await client.get("/api/media/" + endpoint)
            assert response.status_code == 200, (endpoint, response.text)
        search = (await client.get("/api/media/search/sources")).json()["data"]
        assert {row["id"] for row in search["items"]} == set(capabilities["search_sources"])
        assert {"share.analyze", "subscription.search", "acquisition.offline", "transfer.execute", "subscription.batch_run"} <= runtime.registry.kinds
        assert (await client.get("/api/media/share-analyses/nonexistent")).status_code == 404


class _TmdbBoundary:
    async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
        assert (media_type, tmdb_id) == ("movie", 32)
        return {"id": tmdb_id, "title": "Fixture Film", "release_date": "2024-01-01"}


async def _read(client, route, **params):
    response = await client.get("/api/media/" + route, params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _submit_forward(client, payload, headers):
    response = await client.post("/api/v1/subscribe/", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    receipt = response.json()["data"]
    assert receipt["status"] == "accepted"
    return receipt


async def _hotlist_reuses_queued_forward_run(runtime, monkeypatch, subscription_id, forward_job_id):
    import json
    from types import SimpleNamespace

    from douban_hotlist import pending_flow, pending_store, store
    from douban_hotlist.models import HotlistItem
    from douban_hotlist.resolver_subscription_ops import ensure_auto_subscription
    from tests.unit.test_hotlist_pending_reliability import KEY

    chat_id = 701
    store.upsert_subscription(chat_id=chat_id, list_key=KEY, filters={"auto_rules": {}})
    generation = store.get_subscription(chat_id=chat_id, list_key=KEY)["generation"]
    item = HotlistItem("42", "Fixture Film", 2024, "movie", 1, "https://movie.douban.com/subject/42/")
    pending_store.put_pending(chat_id=chat_id, list_key=KEY, item=item, source="fixture", expected_generation=generation)

    async def evaluate(*args, **kwargs):
        return SimpleNamespace(status="accept", reasons=[]), {}

    async def resolve(subject_id, **kwargs):
        assert subject_id == item.subject_id
        return await ensure_auto_subscription(tmdb_id=32, media_type="movie", name=item.title)

    monkeypatch.setattr(pending_flow, "evaluate_item", evaluate)
    result = await pending_flow.consume_pending(
        chat_id=chat_id,
        list_key=KEY,
        subject_id=item.subject_id,
        generation=generation,
        resolver=resolve,
    )
    assert result["reason"] == "already_subscribed"
    (receipt,) = await runtime.db.fetchall("SELECT response_json FROM mw_idempotency WHERE operation='subscription.ensure' AND actor_key='hotlist:701'")
    hotlist = json.loads(receipt["response_json"])
    assert hotlist["subscription"]["subscription_id"] == subscription_id
    assert (hotlist["created"], hotlist["changed"]) == (False, False)
    assert (hotlist["initial_job"]["job_id"], hotlist["initial_job"]["created"]) == (forward_job_id, False)


@pytest.mark.asyncio
@pytest.mark.usefixtures("hotlist_env")
async def test_tg_admin_forward_and_hotlist_share_subscription_and_active_run(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from fastapi import FastAPI

    from forward_bridge.routes_subscription import subscription_router
    from integrations.media_workflows.credentials import credential_ref
    from integrations.media_workflows.pansou import PansouSource
    from ports.app_context import bind_ctx, reset_ctx
    from tg_bot.features.mediahelp import handlers

    def forbidden(*args, **kwargs):
        pytest.fail("The cross-entry native flow attempted a MediaHelp operation or an unmocked HTTP request")

    for boundary in (
        "forward_bridge.client.get_client",
        "forward_bridge.endpoints.get_client",
        "forward_bridge.auth.get_http_client",
        "forward_bridge.subscription_api.ensure_mediahelp_subscription",
        "tg_bot.features.mediahelp.handlers.have_token",
        "tg_bot.features.mediahelp.handlers.create_mediahelp_sub_task",
    ):
        monkeypatch.setattr(boundary, forbidden)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", forbidden)

    messages, search_requests = [], []

    async def send(chat_id, text, **options):
        assert chat_id == 700
        messages.append(text)

    async def tmdb_search(query, *, max_candidates):
        assert query == "Fixture Film"
        return [SimpleNamespace(tmdb_id=32, media_type="movie", title="Fixture Film", year=2024, extra={})]

    async def pansou_get(url, params, timeout):
        assert url == "https://search.example.test/api/search"
        search_requests.append(params["kw"])
        return httpx.Response(200, json={"code": 0, "data": {"total": 0}})

    monkeypatch.setattr(handlers, "tg_send_message", send)
    monkeypatch.setattr(handlers, "search_candidates_via_tmdb", tmdb_search)
    monkeypatch.setattr(PansouSource, "_get", staticmethod(pansou_get))

    path = tmp_path / "cross-entry.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    runtime = app.state.media_workflows
    runtime.backend = runtime.settings.MEDIA_SUBSCRIPTION_BACKEND = "native"
    runtime.settings.MEDIAHELP_BASE = "https://legacy-mediahelp.example.test"
    runtime.settings.MEDIAHELP_TOKEN = "fixture-legacy-token"
    runtime.settings.FORWARD_BRIDGE_TOKEN = "fixture-forward"
    # /search 没配 TMDB Key 时直接回原因、不去搜；TMDB 搜索和网关都已换成替身，只需要「已配置」
    runtime.settings.TMDB_API_KEY = "fixture-tmdb-key"
    monkeypatch.setattr("ports.settings_provider._PROVIDER_SINGLETON", lambda: runtime.settings)
    monkeypatch.setattr("forward_bridge.config._cur_settings", lambda: runtime.settings)

    bridge = FastAPI()
    bridge.include_router(subscription_router)
    forward_payload = {"tmdbid": "32", "type": "movie", "name": "Fixture Film"}
    forward_headers = {"X-Forward-Token": "fixture-forward"}

    token = bind_ctx(SimpleNamespace(tmdb_gateway=_TmdbBoundary()))
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://admin.test") as admin,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=bridge), base_url="http://forward.test") as forward,
        ):
            binding = (await runtime.library.confirm_binding(None, "principal", credential_ref("fixture-credential"))).binding_id
            config = await _read(admin, "config")
            configured = await admin.patch(
                "/api/media/config",
                headers={"Idempotency-Key": "enable-pansou"},
                json={
                    "expected_revision": config["revision"],
                    "patch": {"search": {"sources": [{"id": "pansou", "enabled": True}], "pansou": {"base_url": "https://search.example.test"}}},
                },
            )
            assert configured.status_code == 200, configured.text

            await handlers.handle_cmd_search(700, 99, "Fixture Film")
            assert "订阅已受理" in messages[-1]
            (definition,) = (await _read(admin, "subscriptions"))["items"]
            subscription_id, tg_job_id = definition["subscription_id"], definition["latest_job_id"]
            assert (definition["owner_key"], definition["created_by"], definition["created_origin"]) == ("library:default", "tg:99", "tg")
            assert definition["target"] == {"binding_id": binding, "root_id": "0"}
            tg_job = await _read(admin, f"jobs/{tg_job_id}")
            assert (tg_job["subject_ref"], tg_job["state"]) == (subscription_id, "queued")

            denied = await forward.post("/api/v1/subscribe/", json=forward_payload)
            assert denied.status_code == 401
            active = await _submit_forward(forward, forward_payload, forward_headers)
            assert active["uuid"] == subscription_id
            assert (active["job"]["job_id"], active["job"]["created"]) == (tg_job_id, False)

            await advance_job(runtime.runner, runtime.jobs, tg_job_id)
            first_run = await _read(admin, f"jobs/{tg_job_id}")
            assert first_run["state"] == "succeeded", first_run
            assert first_run["result"]["outcome"] == "no_update"
            assert search_requests == ["Fixture Film", "Fixture Film 2024"]

            execution = await _submit_forward(forward, forward_payload, forward_headers)
            forward_job_id = execution["job"]["job_id"]
            assert execution["uuid"] == subscription_id
            assert execution["job"]["created"] and forward_job_id != tg_job_id
            queued = await _read(admin, f"jobs/{forward_job_id}")
            assert (queued["kind"], queued["subject_ref"], queued["state"]) == ("subscription.run", subscription_id, "queued")
            assert (queued["context"]["origin"], queued["context"]["actor_key"]) == ("forward", "forward:bridge")

            await _hotlist_reuses_queued_forward_run(runtime, monkeypatch, subscription_id, forward_job_id)
            (final,) = (await _read(admin, "subscriptions"))["items"]
            assert (final["subscription_id"], final["latest_job_id"], final["created_by"]) == (subscription_id, forward_job_id, "tg:99")
            runs = (await _read(admin, "jobs", subject_ref=subscription_id, kind="subscription.run"))["items"]
            assert {row["job_id"]: row["state"] for row in runs} == {tg_job_id: "succeeded", forward_job_id: "queued"}

            await advance_job(runtime.runner, runtime.jobs, forward_job_id)
            finished = await _read(admin, f"jobs/{forward_job_id}")
            assert (finished["state"], finished["result"]["outcome"]) == ("succeeded", "no_update")
            assert search_requests == ["Fixture Film", "Fixture Film 2024"] * 2
    finally:
        reset_ctx(token)
