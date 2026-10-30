import json
from unittest.mock import AsyncMock
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException, Request

from forward_bridge import routes, sub_cache
from rex_bridge.auth import RexBinding
from rex_bridge.models import RexSubscribePayload


def body(response):
    return json.loads(response.body)


def login_request(username="sample-user", password="sample-password"):
    data = urlencode({"username": username, "password": password}).encode()

    async def receive():
        return {"type": "http.request", "body": data, "more_body": False}

    return Request({"type": "http", "method": "POST", "headers": [(b"content-type", b"application/x-www-form-urlencoded")]}, receive)


@pytest.mark.asyncio
async def test_list_keeps_canonical_username_filter_and_metadata(rex_env):
    response = await rex_env.service.list_subscriptions(rex_env.binding, "sample-user")
    rows = body(response)["data"]
    assert [row["tmdbid"] for row in rows] == [1399, 1410]
    assert rows[0]["type"] == "电视剧"
    assert rows[0]["year"] == "2011"
    assert type(rows[0]["id"]) is int
    assert "raw" not in rows[0]
    assert "uuid" not in rows[0]
    with pytest.raises(HTTPException) as exc:
        await rex_env.service.list_subscriptions(rex_env.binding, "another-user")
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_list_refresh_is_delegated_to_canonical_cache(rex_env):
    await rex_env.service.list_subscriptions(rex_env.binding, " sample-user ", refresh=True)
    routes.refresh_sub_cache.assert_awaited_once_with(force=True)


@pytest.mark.asyncio
async def test_status_uses_canonical_season_and_pending_truth(rex_env):
    service = rex_env.service
    subscribed = body(await service.status("tmdb:1399", season=1))
    assert subscribed["data"]["tmdbid"] == 1399
    identity = subscribed["data"]["id"]
    assert body(await service.status("tmdb:1399", season=2))["data"] is None
    await rex_env.state.mark_pending((1420, 1), "sub")
    pending = body(await service.status("tmdb:1420", season=1))
    assert type(pending["data"]["id"]) is int
    assert pending["data"]["tmdbid"] == 1420
    assert pending["meta"]["status"] == "pending_subscribe"
    await rex_env.state.mark_pending((1399, 1), "unsub")
    pending_unsub = body(await service.status("tmdb:1399", season=1))
    assert pending_unsub["data"] is None
    assert pending_unsub["meta"]["status"] == "pending_unsubscribe"
    await rex_env.state.clear_pending((1399, 1))
    rex_env.cache[1399]["uuid"] = "refreshed-upstream-uuid"
    assert body(await service.status("tmdb:1399", season=1))["data"]["id"] == identity


@pytest.mark.asyncio
async def test_status_refresh_is_delegated_and_unknown_media_is_null(rex_env):
    response = await rex_env.service.status("tmdb:9999", season=1, refresh=True)
    assert body(response)["data"] is None
    assert body(response)["success"] is True
    routes.refresh_sub_cache.assert_awaited_once_with(force=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("runtime_user", ["another-user", ""])
async def test_runtime_account_switch_invalidates_rex_session(rex_env, runtime_user):
    token = await rex_env.sessions.issue(rex_env.binding, ttl_sec=60)
    rex_env.service.runtime_username = lambda: runtime_user
    with pytest.raises(HTTPException) as exc:
        await rex_env.service.authenticate("Bearer " + token)
    assert exc.value.status_code == 401
    assert exc.value.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.asyncio
async def test_authenticate_uses_current_binding_and_real_session(rex_env):
    token = await rex_env.sessions.issue(rex_env.binding, ttl_sec=60)
    assert await rex_env.service.authenticate("bearer " + token) == rex_env.binding
    rex_env.service.binding = lambda: RexBinding(rex_env.binding.username, "http://changed.test")
    with pytest.raises(HTTPException) as exc:
        await rex_env.service.authenticate("Bearer " + token)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("authorization", [None, "", "Basic sample", "Bearer", "Bearer token extra", "Bearer forward-mediahelp-bridge"])
async def test_authenticate_rejects_missing_malformed_or_canonical_placeholder(rex_env, authorization):
    with pytest.raises(HTTPException) as exc:
        await rex_env.service.authenticate(authorization)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["status", "unsubscribe"])
async def test_invalid_media_path_does_not_become_not_subscribed(rex_env, method):
    with pytest.raises(HTTPException) as exc:
        await getattr(rex_env.service, method)("imdb:123")
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_disabled_season_filter_retains_existing_work_level_semantics(rex_env, monkeypatch):
    monkeypatch.setattr(sub_cache, "get_enable_season_filter", lambda: False)
    assert body(await rex_env.service.status("tmdb:1399", season=2))["data"] is not None


@pytest.mark.asyncio
async def test_invalid_season_preserves_canonical_error(rex_env):
    response = await rex_env.service.status("tmdb:1399", season=-1)
    assert response.status_code == 422
    payload = body(response)
    assert payload["success"] is False
    assert payload["code"] == "INVALID_SEASON"
    assert "must be non-negative" in payload["data"]["detail"]
    assert "ok" not in payload


@pytest.mark.asyncio
async def test_login_issues_real_bound_session_after_canonical_login(rex_env):
    response = await rex_env.service.login(login_request(" sample-user "))
    payload = body(response)
    assert response.status_code == 200
    assert payload["success"] is True
    assert payload["token_type"] == "bearer"
    assert payload["expires_in"] == 60
    assert payload["access_token"] != "forward-mediahelp-bridge"
    assert await rex_env.service.authenticate("Bearer " + payload["access_token"]) == rex_env.binding
    rex_env.login.assert_awaited_once_with("sample-user", "sample-password")
    routes.refresh_sub_cache.assert_awaited_once_with(force=True)


@pytest.mark.asyncio
async def test_wrong_login_username_is_checked_against_mediahelp_but_never_touches_upstream_account(rex_env):
    # 用户名不对也照样拿提交的账号密码请求 MediaHelp（状态码和耗时都跟用户名对不对无关），
    # MediaHelp 接受了也回和密码错同一个 401，不保存它返回的 token、不改绑定的凭据。
    response = await rex_env.service.login(login_request("another-user"))
    assert response.status_code == 401
    assert body(response)["success"] is False
    assert body(response)["code"] == "MEDIAHELP_LOGIN_FAILED"
    rex_env.login.assert_awaited_once_with("another-user", "sample-password")
    rex_env.save.assert_not_awaited()
    assert rex_env.upstream.token == "previous-upstream-token"


@pytest.mark.asyncio
@pytest.mark.parametrize("username", ["sample-user", "another-user"])
async def test_unreachable_mediahelp_gets_502_whatever_the_username(rex_env, username):
    from forward_bridge.auth import MediaHelpLoginOutcome

    rex_env.login.return_value = MediaHelpLoginOutcome(ok=False, failure="unreachable", reason="ConnectError")

    response = await rex_env.service.login(login_request(username))

    assert response.status_code == 502
    assert body(response)["code"] == "MEDIAHELP_UNREACHABLE"
    rex_env.login.assert_awaited_once_with(username, "sample-password")
    rex_env.save.assert_not_awaited()


@pytest.mark.asyncio
async def test_mediahelp_rate_limit_passes_how_long_to_wait_to_rex(rex_env):
    from forward_bridge.auth import MediaHelpLoginOutcome

    rex_env.login.return_value = MediaHelpLoginOutcome(ok=False, failure="rate_limited", status_code=429, reason="http_429", retry_after_sec=90)

    response = await rex_env.service.login(login_request())

    assert response.status_code == 503
    assert response.headers["retry-after"] == "90"
    payload = body(response)
    assert payload["code"] == "MEDIAHELP_RATE_LIMITED"
    assert payload["message"] == "MediaHelp 在限流：这次不算登录失败。请等 2 分钟后再试。"
    rex_env.save.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("username,password", [("", "sample-password"), ("sample-user", ""), ("sample-user", "  ")])
async def test_empty_login_form_rejected_before_touching_upstream(rex_env, username, password):
    with pytest.raises(HTTPException) as exc:
        await rex_env.service.login(login_request(username, password))
    assert exc.value.status_code == 422
    rex_env.login.assert_not_awaited()


@pytest.mark.asyncio
async def test_canonical_login_failure_never_issues_session(rex_env, monkeypatch):
    rex_env.login.side_effect = None
    rex_env.login.return_value = False
    issue = AsyncMock(wraps=rex_env.sessions.issue)
    monkeypatch.setattr(rex_env.sessions, "issue", issue)
    response = await rex_env.service.login(login_request())
    assert response.status_code == 401
    assert body(response)["success"] is False
    assert body(response)["code"] == "MEDIAHELP_LOGIN_FAILED"
    issue.assert_not_awaited()


@pytest.mark.asyncio
async def test_unreachable_mediahelp_is_reported_as_unreachable_and_not_counted(rex_env, monkeypatch):
    from forward_bridge import login_guard
    from forward_bridge.auth import MediaHelpLoginOutcome

    rex_env.login.return_value = MediaHelpLoginOutcome(ok=False, failure="unreachable", reason="ConnectError")
    issue = AsyncMock(wraps=rex_env.sessions.issue)
    monkeypatch.setattr(rex_env.sessions, "issue", issue)

    responses = [await rex_env.service.login(login_request()) for _ in range(6)]

    assert [r.status_code for r in responses] == [502] * 6
    payload = body(responses[0])
    assert payload["success"] is False
    assert payload["code"] == "MEDIAHELP_UNREACHABLE"
    assert payload["message"].startswith("MediaHelp 连不上")
    issue.assert_not_awaited()
    assert login_guard.get_login_guard().retry_after("unknown") == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["binding", "runtime"])
async def test_login_rejects_binding_change_before_issuing_session(rex_env, monkeypatch, change):
    async def login_then_switch(username, password):
        if change == "binding":
            rex_env.service.binding = lambda: RexBinding("another-user", rex_env.binding.base)
        else:
            rex_env.service.runtime_username = lambda: "another-user"
        return True

    rex_env.login.side_effect = login_then_switch
    issue = AsyncMock(wraps=rex_env.sessions.issue)
    monkeypatch.setattr(rex_env.sessions, "issue", issue)
    with pytest.raises(HTTPException) as exc:
        await rex_env.service.login(login_request())
    assert exc.value.status_code == 503
    issue.assert_not_awaited()


@pytest.mark.asyncio
async def test_upstream_success_with_session_store_failure_returns_503_without_token_rollback(rex_env, monkeypatch):
    monkeypatch.setattr(rex_env.kv, "set_json", AsyncMock(side_effect=RuntimeError("session store unavailable")))
    with pytest.raises(HTTPException) as exc:
        await rex_env.service.login(login_request())
    assert exc.value.status_code == 503
    rex_env.login.assert_awaited_once()
    assert rex_env.upstream.token == "updated-upstream-token"
    routes.refresh_sub_cache.assert_awaited_once_with(force=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["subscribe", "unsubscribe"])
async def test_schedule_failure_preserves_canonical_error_and_clears_pending(rex_env, monkeypatch, operation):
    def fail_schedule(coro, **kwargs):
        raise RuntimeError("sample task scheduling failure")

    monkeypatch.setattr(routes, "create_task_logged", fail_schedule)
    if operation == "subscribe":
        response = await rex_env.service.subscribe(RexSubscribePayload(tmdbid="1420", season=1, type="电视剧"))
    else:
        response = await rex_env.service.unsubscribe("tmdb:1420", season=1)
    assert response.status_code == 500
    payload = body(response)
    assert payload["success"] is False
    expected_action = "subscribe" if operation == "subscribe" else "unsubscribe"
    assert payload["code"] == f"forward.bridge.{expected_action}_task_failed"
    assert payload["data"]["detail"] == "sample task scheduling failure"
    assert "ok" not in payload
    assert not rex_env.state.pending_active((1420, 1), kind="sub")
    assert not rex_env.state.pending_active((1420, 1), kind="unsub")
