from __future__ import annotations

import asyncio
import copy
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

import httpx
import pytest
import pytest_asyncio
from fastapi import HTTPException, Request

import forward_bridge.client as client_module
import forward_bridge.endpoints as endpoints
import forward_bridge.mediahelp_subscription_gateway as gateway
import forward_bridge.notifications as notifications
import forward_bridge.state as state_module
import forward_bridge.subscription_state_repo as state_repo
import forward_bridge.subscription_workflow as workflow
import rex_bridge.service as service_module
from core.storage.blob_store import AsyncMemoryKVStore
from forward_bridge import routes, sub_cache, sub_ops, subscription_coordination, subscription_receipts, subscriptions_tasks
from forward_bridge.auth import MediaHelpLoginOutcome
from forward_bridge.models import ForwardSubscribePayload
from forward_bridge.notify_ctx import get_notify_ctx, reset_notify_ctx, set_notify_ctx
from forward_bridge.state import ForwardState
from notifier import mediahelp_notify
from notifier.worker import NotificationWorker
from ports.worker import EnqueueResult, EnqueueStatus
from rex_bridge.auth import RexBinding, RexSessions
from rex_bridge.models import RexSubscribePayload
from rex_bridge.service import RexService
from tests.helpers.mediahelp_login import patch_mediahelp_login


def login_request() -> Request:
    data = urlencode({"username": "audit-user", "password": "synthetic-password"}).encode()

    async def receive():
        return {"type": "http.request", "body": data, "more_body": False}

    return Request({"type": "http", "method": "POST", "headers": [(b"content-type", b"application/x-www-form-urlencoded")]}, receive)


def text(content) -> str:
    return content.text.replace("\u200b", "")


def entry(seasons=None, *, tmdb_id=1399, media_type="tv") -> dict:
    return {
        "name": "Audit Show",
        "uuid": f"00000000-0000-4000-8000-{tmdb_id:012d}",
        "cron": "0 */6 * * *",
        "params": {
            "tmdb_id": tmdb_id,
            "media_type": media_type,
            "selected_seasons": list([1] if seasons is None else seasons),
            "target_directory": "audit-directory",
            "account_identifier": "audit-account",
            "quality_preference": "auto",
            "user_custom_links": ["https://audit.invalid/share"],
        },
    }


@pytest_asyncio.fixture
async def notification_env(monkeypatch, tmp_path):
    external_http = AsyncMock(side_effect=AssertionError("unexpected external HTTP"))
    monkeypatch.setattr(httpx.AsyncClient, "send", external_http)
    kv, state, cache = AsyncMemoryKVStore(), ForwardState(), {}
    remote = {}
    monkeypatch.setattr(subscription_coordination, "coordination_root", lambda: tmp_path / "coordination")
    monkeypatch.setattr(subscription_receipts, "coordination_root", lambda: tmp_path / "coordination")
    monkeypatch.setattr(state_module, "get_kv_store_async", lambda: kv)
    monkeypatch.setattr(routes, "_STATE", state)
    for module in (sub_cache, sub_ops, subscriptions_tasks, state_repo):
        monkeypatch.setattr(module, "SUB_CACHE", cache)
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)
    monkeypatch.setattr(sub_cache, "SUB_CACHE_TIME", 0)
    monkeypatch.setattr(sub_cache, "SUB_CACHE_LAST_REFRESH_ATTEMPT", 0)

    async def list_remote(*, strict=False):
        return copy.deepcopy(list(remote.values()))

    listing = AsyncMock(side_effect=list_remote)
    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    monkeypatch.setattr(workflow, "get_enable_season_filter", lambda: True)
    monkeypatch.setattr(sub_cache, "get_enable_season_filter", lambda: True)
    monkeypatch.setattr(routes, "get_forward_bridge_debug", lambda: False)
    monkeypatch.setattr(routes, "get_mediahelp_base", lambda: "http://audit.invalid")
    login = AsyncMock(return_value=True)
    patch_mediahelp_login(monkeypatch, login)
    monkeypatch.setattr(routes, "persist_mediahelp_token_to_env", lambda **kwargs: True)
    monkeypatch.setattr(service_module, "session_ttl", lambda: 60)
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://audit.invalid/api/v1/subscription")
    monkeypatch.setattr(gateway, "_url_create_sub", lambda: "http://audit.invalid/api/v1/subscription/create")

    async def request(method, url, **kwargs):
        if method == "POST":
            assert url == "http://audit.invalid/api/v1/subscription/create"
            params = copy.deepcopy(kwargs["json"])
            number = params["tmdb_id"]
            record = entry(params["selected_seasons"], tmdb_id=number, media_type=params["media_type"])
            record["params"] = params
            remote[number] = record
            return 200, {"code": 0, "message": "ok", "data": {"uuid": record["uuid"]}}, None, "ok"
        assert method in {"PUT", "DELETE"}
        record = next((item for item in remote.values() if url == f"http://audit.invalid/api/v1/subscription/{item['uuid']}"), None)
        assert record is not None, f"unknown remote subscription: {url}"
        if method == "PUT":
            record.update(copy.deepcopy(kwargs["json"]))
        else:
            remote.pop(record["params"]["tmdb_id"])
        return 200, {"code": 0, "message": "ok"}, None, "ok"

    wire = AsyncMock(side_effect=request)
    monkeypatch.setattr(sub_ops, "mh_request_json", wire)
    monkeypatch.setattr(gateway, "mh_request_json", wire)
    monkeypatch.setattr(gateway, "mh_get_defaults", AsyncMock(return_value={}))
    monkeypatch.setattr(gateway, "mh_search_media_by_name", AsyncMock(return_value={"title": "Audit Show", "poster_path": "http://audit.invalid/poster.jpg"}))
    monkeypatch.setattr(gateway, "mh_execute_subscription", AsyncMock(return_value=(True, "ok")))
    binding = RexBinding("audit-user", "http://audit.invalid")
    sessions = RexSessions(lambda: kv)
    service = RexService(sessions, binding=lambda: binding, runtime_username=lambda: binding.username)
    contents, payloads, tasks = [], [], []
    monkeypatch.setattr(mediahelp_notify, "_enqueue_func", contents.append)
    real_emit = mediahelp_notify.emit_mediahelp_event

    def capture_emit(payload):
        payloads.append(payload)
        return real_emit(payload)

    monkeypatch.setattr(notifications, "emit_mediahelp_event", capture_emit)
    real_create = routes.create_task_logged

    def track(coro, *, name, log):
        task = real_create(coro, name=name, log=log)
        tasks.append(task)
        return task

    monkeypatch.setattr(routes, "create_task_logged", track)

    async def drain():
        if tasks:
            await asyncio.wait_for(asyncio.gather(*tasks), timeout=3)
            tasks.clear()

    try:
        yield SimpleNamespace(
            service=service,
            sessions=sessions,
            binding=binding,
            cache=cache,
            remote=remote,
            wire=wire,
            listing=listing,
            login=login,
            contents=contents,
            payloads=payloads,
            drain=drain,
        )
    finally:
        await state.shutdown()
        external_http.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("ok", [True, False])
async def test_rex_login_notification_uses_rex_origin(notification_env, ok):
    env = notification_env
    env.login.return_value = ok
    response = await env.service.login(login_request())
    assert response.status_code == (200 if ok else 401)
    assert len(env.contents) == 1
    assert text(env.contents[0]).startswith("🛰️ 来源：Rex 客户端\n")
    assert "Forward" not in text(env.contents[0])
    assert env.payloads[0].data["login_via"] == "rex"
    assert get_notify_ctx() == {}
    if ok:
        token = json.loads(response.body)["access_token"]
        assert await env.sessions.authenticate(token, env.binding) == env.binding


@pytest.mark.asyncio
async def test_rex_does_not_announce_success_before_session_is_stored(notification_env, monkeypatch):
    env = notification_env
    monkeypatch.setattr(env.sessions, "issue", AsyncMock(side_effect=HTTPException(503, "Rex session store unavailable")))
    with pytest.raises(HTTPException) as error:
        await env.service.login(login_request())
    assert error.value.status_code == 503
    assert not any(p.event == "mediahelp_login_success" for p in env.payloads)
    assert get_notify_ctx() == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("session_available", [True, False])
async def test_login_refresh_reauthentication_does_not_announce_an_unissued_rex_session(notification_env, monkeypatch, session_available):
    env = notification_env
    monkeypatch.setattr(endpoints, "get_mediahelp_state", lambda: SimpleNamespace(login_username="audit-user", login_password="synthetic-password"))
    monkeypatch.setattr(endpoints, "relogin_mediahelp", AsyncMock(return_value=MediaHelpLoginOutcome(ok=True)))

    async def refresh_with_expired_upstream(**kwargs):
        await endpoints._retry_mediahelp_json_after_401(
            status=401,
            data_obj={},
            text_snip="",
            retry_on_401=True,
            with_auth=True,
            original_headers={},
            request_once=AsyncMock(return_value=(200, {}, "ok", 1)),
        )

    monkeypatch.setattr(routes, "refresh_sub_cache", refresh_with_expired_upstream)
    if session_available:
        response = await env.service.login(login_request())
        assert response.status_code == 200
        token = json.loads(response.body)["access_token"]
        assert await env.sessions.authenticate(token, env.binding) == env.binding
    else:
        monkeypatch.setattr(env.sessions, "issue", AsyncMock(side_effect=HTTPException(503, "Rex session store unavailable")))
        with pytest.raises(HTTPException) as error:
            await env.service.login(login_request())
        assert error.value.status_code == 503
    successes = [p for p in env.payloads if p.event == "mediahelp_login_success"]
    assert len(successes) == int(session_available)
    assert all(p.data["source_tag"] == "Rex 客户端" for p in env.payloads)
    assert get_notify_ctx() == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation,event",
    [
        ("create", "mediahelp_sub_created"),
        ("already", "mediahelp_sub_already"),
        ("add_season", "mediahelp_sub_updated_seasons"),
        ("remove_season", "mediahelp_sub_updated_seasons"),
        ("remove_last", "mediahelp_sub_deleted"),
        ("remove_all", "mediahelp_sub_deleted"),
    ],
)
async def test_rex_subscription_notifications_keep_origin_through_jobs(notification_env, operation, event):
    env = notification_env
    if operation != "create":
        env.remote[1399] = entry([1, 2] if operation == "remove_season" else [1])
    if operation.startswith("remove"):
        response = await env.service.unsubscribe("tmdb:1399", season=None if operation == "remove_all" else 1)
    else:
        response = await env.service.subscribe(RexSubscribePayload(tmdbid="1399", name="Audit Show", type="tv", season=2 if operation == "add_season" else 1))
    assert response.status_code == 200
    await env.drain()
    assert env.contents
    assert {c.event for c in env.contents} == {event}
    assert all(text(c).startswith("🛰️ 来源：Rex 客户端\n") for c in env.contents)
    assert all("Forward" not in text(c) for c in env.contents)
    assert any(call.kwargs == {"strict": True} for call in env.listing.await_args_list)
    assert [call.args[0] for call in env.wire.await_args_list] == {
        "create": ["POST"],
        "already": [],
        "add_season": ["PUT"],
        "remove_season": ["PUT"],
        "remove_last": ["DELETE"],
        "remove_all": ["DELETE"],
    }[operation]
    if operation in {"remove_last", "remove_all"}:
        assert env.remote == {}
    else:
        assert (
            env.remote[1399]["params"]["selected_seasons"]
            == {
                "create": [1],
                "already": [1],
                "add_season": [1, 2],
                "remove_season": [2],
            }[operation]
        )
        if operation in {"add_season", "remove_season"}:
            params = env.remote[1399]["params"]
            assert {key: params[key] for key in ("target_directory", "account_identifier", "quality_preference", "user_custom_links")} == {
                key: entry()["params"][key] for key in ("target_directory", "account_identifier", "quality_preference", "user_custom_links")
            }
    assert get_notify_ctx() == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("unavailable", ["token", "media_type", "uuid"])
async def test_rex_unverified_upstream_state_never_writes_or_announces_success(notification_env, monkeypatch, unavailable):
    env = notification_env
    if unavailable == "token":
        monkeypatch.setattr(sub_cache, "have_token", lambda: False)
    else:
        record = entry()
        if unavailable == "media_type":
            record["params"].pop("media_type")
        else:
            record.pop("uuid")
        env.remote[1399] = record

    response = await env.service.subscribe(RexSubscribePayload(tmdbid="1399", name="Audit Show", type="tv", season=2))
    assert response.status_code == 200
    await env.drain()
    env.wire.assert_not_awaited()
    assert [content.event for content in env.contents] == ["mediahelp_sub_create_failed"]
    assert text(env.contents[0]).startswith("🛰️ 来源：Rex 客户端\n")
    assert "unavailable" in text(env.contents[0])
    assert get_notify_ctx() == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["sub", "unsub"])
async def test_business_failure_has_one_readable_rex_notification(notification_env, kind):
    env = notification_env
    env.wire.side_effect = None
    env.wire.return_value = (503, {"message": "synthetic failure"}, None, "synthetic failure")
    if kind == "unsub":
        env.remote[1399] = entry()
        await env.service.unsubscribe("tmdb:1399")
    else:
        await env.service.subscribe(RexSubscribePayload(tmdbid="1399", name="Audit Show", type="tv", season=1))
    await env.drain()
    assert len(env.contents) == 1
    assert text(env.contents[0]).startswith("🛰️ 来源：Rex 客户端\n")
    assert "未知 MediaHelp 事件" not in text(env.contents[0])
    assert "失败" in text(env.contents[0])
    env.wire.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["sub", "unsub"])
async def test_job_crash_keeps_rex_origin_and_uses_failure_template(notification_env, monkeypatch, kind):
    env = notification_env
    upstream = "ensure_mediahelp_subscription_from_payload" if kind == "sub" else "mh_delete_subscription"
    monkeypatch.setattr(routes, upstream, AsyncMock(side_effect=RuntimeError("synthetic job crash")))
    if kind == "sub":
        await env.service.subscribe(RexSubscribePayload(tmdbid="1399", name="Audit Show", type="tv", season=1))
    else:
        await env.service.unsubscribe("tmdb:1399")
    await env.drain()
    assert len(env.contents) == 1
    message = text(env.contents[0])
    assert message.startswith("🛰️ 来源：Rex 客户端\n")
    assert "未知 MediaHelp 事件" not in message
    assert "synthetic job crash" in message


@pytest.mark.asyncio
@pytest.mark.parametrize("async_enqueue", [False, True])
async def test_failed_business_enqueue_still_allows_job_fallback(notification_env, monkeypatch, async_enqueue):
    env, delivered = notification_env, []
    env.remote[1399] = entry()
    env.wire.side_effect = None
    env.wire.return_value = (503, {}, None, "synthetic failure")

    def enqueue(content):
        if content.event == "mediahelp_sub_delete_failed":
            return EnqueueResult.fail(status=EnqueueStatus.QUEUE_FULL, reason="synthetic queue full")
        delivered.append(content)
        return EnqueueResult.ok_result()

    async def enqueue_async(content):
        return enqueue(content)

    monkeypatch.setattr(mediahelp_notify, "_enqueue_func", enqueue_async if async_enqueue else enqueue)
    await env.service.unsubscribe("tmdb:1399")
    await env.drain()
    assert len(delivered) == 1
    assert delivered[0].event == "forward_unsubscribe_failed"
    assert text(delivered[0]).startswith("🛰️ 来源：Rex 客户端\n")
    assert "未知 MediaHelp 事件" not in text(delivered[0])


@pytest.mark.asyncio
async def test_forward_and_rex_parallel_jobs_do_not_mix_sources(notification_env):
    env = notification_env
    env.remote.update({1399: entry(), 1400: entry(tmdb_id=1400)})
    await asyncio.gather(
        env.service.subscribe(RexSubscribePayload(tmdbid="1399", name="Audit Show", type="tv", season=1)),
        routes.handle_forward_subscribe(ForwardSubscribePayload(tmdbid="1400", name="Audit Show", type="tv", season=1)),
    )
    await env.drain()
    sources = {c.media_key: text(c).splitlines()[0] for c in env.contents}
    assert sources["tmdb:1399:s1"] == "🛰️ 来源：Rex 客户端"
    assert sources["tmdb:1400:s1"] == "🛰️ 来源：Forward 客户端"
    env.wire.assert_not_awaited()
    assert get_notify_ctx() == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["json", "response"])
@pytest.mark.parametrize("login_ok", [True, False])
async def test_upstream_401_relogin_preserves_rex_origin(notification_env, monkeypatch, transport, login_ok):
    env = notification_env
    module = endpoints if transport == "json" else client_module
    monkeypatch.setattr(module, "get_mediahelp_state", lambda: SimpleNamespace(login_username="audit-user", login_password="synthetic-password"))
    monkeypatch.setattr(module, "relogin_mediahelp", AsyncMock(return_value=MediaHelpLoginOutcome(ok=login_ok)))
    if transport == "response":
        monkeypatch.setattr(module, "get_client", AsyncMock(return_value=object()))
        monkeypatch.setattr(module, "async_request_with_retry", AsyncMock(side_effect=[httpx.Response(401), httpx.Response(200)]))
    marker = set_notify_ctx({"source_tag": "Rex 客户端", "login_via": "rex"})
    try:
        if transport == "json":
            await endpoints._retry_mediahelp_json_after_401(
                status=401,
                data_obj={},
                text_snip="",
                retry_on_401=True,
                with_auth=True,
                original_headers={},
                request_once=AsyncMock(return_value=(200, {}, "ok", 1)),
            )
        else:
            response = await client_module.mh_request("GET", "http://audit.invalid/api/sample")
            await response.aclose()
        assert len(env.payloads) == 2
        assert all(p.data["login_via"] == "rex" for p in env.payloads)
        assert all(text(c).startswith("🛰️ 来源：Rex 客户端\n") for c in env.contents)
        assert all("Forward" not in text(c) for c in env.contents)
    finally:
        reset_notify_ctx(marker)
    assert get_notify_ctx() == {}


@pytest.mark.asyncio
async def test_rex_notifications_reach_real_worker_with_dedup(notification_env, monkeypatch):
    env, delivered, enqueues = notification_env, [], []
    env.remote[1399] = entry()
    monkeypatch.setenv("ENQUEUE_DEDUP_PERSISTENT", "false")
    from settings.runtime import reload_settings

    reload_settings()

    async def send(content):
        delivered.append(content)

    worker = NotificationWorker(handler=send)
    monkeypatch.setattr(mediahelp_notify, "_enqueue_func", worker.enqueue)
    real_create = mediahelp_notify.create_task_logged

    def track(coro, **kwargs):
        task = real_create(coro, **kwargs)
        enqueues.append(task)
        return task

    monkeypatch.setattr(mediahelp_notify, "create_task_logged", track)
    await worker.start()
    try:
        await env.service.subscribe(RexSubscribePayload(tmdbid="1399", name="Audit Show", type="tv", season=2))
        await env.drain()
        await asyncio.wait_for(asyncio.gather(*enqueues), timeout=3)
        await asyncio.wait_for(worker._queue.join(), timeout=3)
        assert len(delivered) == 1
        assert text(delivered[0]).startswith("🛰️ 来源：Rex 客户端\n")
        assert "📺 已更新订阅季：第 1、2 季" in text(delivered[0])
        assert delivered[0].event == "mediahelp_sub_updated_seasons"
        assert [payload.event for payload in env.payloads] == ["mediahelp_sub_updated_seasons", "mediahelp_sub_updated_seasons"]
        assert env.remote[1399]["params"]["selected_seasons"] == [1, 2]
    finally:
        await worker.stop()
