"""Exercise the MediaHelp compatibility options through Forward and Rex HTTP."""

import json

import httpx
import pytest
from fastapi import FastAPI

from core.storage.blob_store import AsyncMemoryKVStore
from tests.integration.media_workflows.test_native_entrypoints import native_env as _native_env

native_env = _native_env


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["forward", "rex"])
@pytest.mark.parametrize(
    "season_filter,season,existing,mode,seasons",
    [
        pytest.param(False, 2, None, "all", [], id="filter-off"),
        pytest.param(False, 2, 1, "explicit", [1], id="filter-off-existing-s01"),
        pytest.param(True, 2, None, "explicit", [2], id="filter-on"),
        pytest.param(True, 0, None, "explicit", [0], id="filter-on-s00"),
    ],
)
async def test_bridge_subscription_respects_season_filter(native_env, monkeypatch, entry, season_filter, season, existing, mode, seasons):
    from application.usecases.subscription_entrypoints import library_actor, subscription_payload
    from forward_bridge.routes_subscription import subscription_router
    from rex_bridge.auth import RexSessions
    from rex_bridge.routes import register_error_handlers
    from rex_bridge.routes import router as rex_router
    from rex_bridge.service import RexService

    def no_network(*args, **kwargs):
        pytest.fail("unexpected external request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)
    db, backend, settings = native_env
    settings.ENABLE_SEASON_FILTER = season_filter
    if existing is not None:
        actor = library_actor("tg", "42")
        await backend.ensure(actor, subscription_payload(42, "Fixture TV", "tv", existing, run_immediately=False), "existing-s01")
    app = FastAPI()
    if entry == "rex":
        store = AsyncMemoryKVStore()
        app.state.rex_service = RexService(RexSessions(lambda: store), runtime_username=no_network)
        app.include_router(rex_router)
        register_error_handlers(app)
    else:
        app.include_router(subscription_router)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://entry.test") as client:
        if entry == "rex":
            login = await client.post("/api/v1/login/access-token", data={"username": "local", "password": "fixture-password"})
            assert login.status_code == 200, login.text
            headers = {"Authorization": "Bearer " + login.json()["access_token"]}
            path = "/api/v1/subscribe"
        else:
            headers = {"X-Forward-Token": "fixture-forward"}
            path = "/api/v1/subscribe/"
        response = await client.post(path, headers=headers, json={"tmdbid": "42", "type": "tv", "name": "Fixture TV", "season": season})

    assert response.status_code == 200, response.text
    row = await db.fetchone("SELECT selection_json FROM mw_subscriptions WHERE tmdb_id=42")
    assert json.loads(row["selection_json"]) == {"mode": mode, "seasons": seasons, "include_specials": 0 in seasons}


@pytest.mark.asyncio
async def test_compatibility_replays_season_selection_when_filter_changes(native_env):
    from forward_bridge.models import ForwardSubscribePayload
    from forward_bridge.subscription_api import ensure_native_from_payload

    _, _, settings = native_env
    settings.ENABLE_SEASON_FILTER = True
    payload = ForwardSubscribePayload(tmdbid="43", type="tv", name="Fixture TV", season=2)
    result = await ensure_native_from_payload(payload, key="scope-replay")
    settings.ENABLE_SEASON_FILTER = False
    assert await ensure_native_from_payload(payload, key="scope-replay") == result
    assert result["subscription"]["selection"]["seasons"] == [2]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "manual_config,policy,effective_sources",
    [
        pytest.param(None, {}, ["manual", "pansou"], id="unconfigured"),
        pytest.param(False, {}, ["manual", "pansou"], id="disabled"),
        pytest.param(True, {"search_sources": ["pansou"]}, ["manual", "pansou"], id="excluded"),
        pytest.param(True, {"source_providers": ["aliyun"]}, ["pansou"], id="provider-excluded"),
        pytest.param(True, {}, ["manual", "pansou"], id="eligible"),
    ],
)
async def test_telegram_share_receipt_explains_when_saved_source_can_participate(native_env, monkeypatch, manual_config, policy, effective_sources):
    from application.usecases.subscription_entrypoints import library_actor, subscription_payload
    from tg_bot.features.share.share_usecase import handle_share_link

    def no_network(*args, **kwargs):
        pytest.fail("unexpected external request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)
    db, backend, _ = native_env
    if manual_config is not None:
        await db.execute(
            "UPDATE mw_config_versions SET payload_json=json_insert(payload_json,'$.search.sources[#]',json(?)) WHERE revision=1",
            (json.dumps({"id": "manual", "enabled": manual_config}),),
        )
    actor = library_actor("tg", "42")
    if policy:
        intent = subscription_payload(44, "Fixture Movie", "movie", None, run_immediately=False)
        await backend.ensure(actor, {**intent, "lifecycle": "paused", "policy": policy}, "configure-saved-source")

    for _ in range(2):
        receipt = await handle_share_link(42, 44, "https://115.com/s/fixture", media_type="movie", picked={"title": "Fixture Movie"})
        assert "已保存 115 分享来源" in receipt.text
        assert "本次未提交运行" in receipt.text
        if "manual" in effective_sources:
            assert "订阅已暂停，请先在订阅管理中恢复，再用 /run m44 执行" in receipt.text
            assert "当前不会参与订阅搜索" not in receipt.text
        else:
            assert "当前订阅策略禁用了该网盘来源，此链接当前不会参与订阅搜索" in receipt.text
            assert "/run" not in receipt.text

    row = await db.fetchone("SELECT subscription_id,manual_sources_json FROM mw_subscriptions WHERE tmdb_id=44")
    (source,) = json.loads(row["manual_sources_json"])
    assert (source["resource_kind"], source["provider_id"], source["enabled"]) == ("share", "pan115", True)
    subscription = await backend.get(actor, row["subscription_id"])
    assert subscription["lifecycle"] == "paused"
    assert subscription["effective_sources"] == effective_sources
    assert (await db.fetchone("SELECT count(*) FROM mw_jobs"))[0] == 0
