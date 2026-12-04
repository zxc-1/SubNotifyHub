import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import rex_bridge.auth as auth
import rex_bridge.routes as rex_routes
import rex_bridge.service as rex_service
from core.cache import persist_cache
from core.storage.blob_store import AsyncSQLiteKVStore
from forward_bridge import route_dependencies
from forward_bridge import routes as canonical
from rex_bridge.auth import RexSessions
from rex_bridge.main import build_rex_app


@pytest.fixture
def rex_client(rex_env):
    with TestClient(build_rex_app(service=rex_env.service)) as client:
        yield client


def login_headers(client):
    response = client.post("/api/v1/login/access-token", data={"username": "sample-user", "password": "test-only-password"})
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 60
    assert body["access_token"] != "forward-mediahelp-bridge"
    return {"Authorization": "Bearer " + body["access_token"]}


def test_login_list_status_and_subject_boundary(rex_client, rex_env):
    headers = login_headers(rex_client)
    rex_env.login.assert_awaited_once_with("sample-user", "test-only-password")
    response = rex_client.get("/api/v1/subscribe/user/sample-user", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert [row["tmdbid"] for row in body["data"]] == [1399, 1410]
    assert body["data"][0]["id"] == 2799
    assert body["data"][0]["type"] == "电视剧"
    assert "ok" not in body
    rejected = rex_client.get("/api/v1/subscribe/user/another-user", headers=headers)
    assert rejected.status_code == 403
    assert rejected.json()["success"] is False
    subscribed = rex_client.get("/api/v1/subscribe/media/tmdb:1399?season=1", headers=headers)
    assert subscribed.json()["data"]["id"] == 2799
    assert rex_client.get("/api/v1/subscribe/media/tmdb:1399?season=2", headers=headers).json()["data"] is None
    assert rex_client.get("/api/v1/subscribe/user/sample-user").status_code == 401
    placeholder = rex_client.get("/api/v1/subscribe/user/sample-user", headers={"Authorization": "Bearer forward-mediahelp-bridge"})
    assert placeholder.status_code == 401
    assert placeholder.json()["success"] is False


def test_refresh_query_reaches_canonical_workflow(rex_client, rex_env):
    headers = login_headers(rex_client)
    canonical.refresh_sub_cache.reset_mock()
    response = rex_client.get("/api/v1/subscribe/user/sample-user?refresh=true", headers=headers)
    assert response.status_code == 200
    canonical.refresh_sub_cache.assert_awaited_once_with(force=True)
    canonical.refresh_sub_cache.reset_mock()
    response = rex_client.get("/api/v1/subscribe/media/tmdb:1399?refresh=true", headers=headers)
    assert response.status_code == 200
    canonical.refresh_sub_cache.assert_awaited_once_with(force=True)


def test_wrong_account_does_not_change_global_upstream_session(rex_client, rex_env):
    # MediaHelp 接受了另一个账号也不保存它的 token
    response = rex_client.post("/api/v1/login/access-token", data={"username": "another-user", "password": "test-only-password"})
    assert response.status_code == 401
    assert response.json()["success"] is False
    rex_env.login.assert_awaited_once_with("another-user", "test-only-password")
    rex_env.save.assert_not_awaited()
    assert rex_env.upstream.token == "previous-upstream-token"


def test_login_does_not_require_a_previous_bearer(rex_client, rex_env):
    response = rex_client.post(
        "/api/v1/login/access-token",
        headers={"Authorization": "Bearer expired-session"},
        data={"username": "sample-user", "password": "test-only-password"},
    )
    assert response.status_code == 200
    assert response.json()["success"] is True
    rex_env.login.assert_awaited_once()


@pytest.mark.parametrize("path", ["/api/v1/subscribe", "/api/v1/subscribe/"])
def test_post_does_not_redirect_and_keeps_scheduling_failure(rex_client, monkeypatch, path):
    headers = login_headers(rex_client)

    def fail_schedule(coro, **kwargs):
        raise RuntimeError("test scheduling unavailable")

    monkeypatch.setattr(canonical, "create_task_logged", fail_schedule)
    response = rex_client.post(path, headers=headers, json={"tmdbid": "1420", "type": "电视剧", "season": "1"}, follow_redirects=False)
    assert response.status_code == 500
    body = response.json()
    assert body["success"] is False
    assert body["code"] == "forward.bridge.subscribe_task_failed"
    assert body["data"]["failure_stage"] == "forward_bridge"
    assert body["trace_id"] is not None
    assert "ok" not in body
    assert "location" not in response.headers


def test_delete_keeps_scheduling_failure(rex_client, monkeypatch):
    headers = login_headers(rex_client)

    def fail_schedule(coro, **kwargs):
        raise RuntimeError("test scheduling unavailable")

    monkeypatch.setattr(canonical, "create_task_logged", fail_schedule)
    response = rex_client.delete("/api/v1/subscribe/media/tmdb:1399?season=1", headers=headers)
    assert response.status_code == 500
    body = response.json()
    assert body["success"] is False
    assert body["code"] == "forward.bridge.unsubscribe_task_failed"
    assert body["data"]["failure_stage"] == "forward_bridge"


def test_validation_is_json_and_does_not_echo_input(rex_client):
    headers = login_headers(rex_client)
    marker = "test-sensitive-invalid-value"
    response = rex_client.post("/api/v1/subscribe", headers=headers, json={"tmdbid": marker, "password": marker})
    assert response.status_code == 422
    body = response.json()
    assert body["success"] is False
    assert body["code"] == "rex.validation"
    assert marker not in response.text
    assert body["data"]["errors"]
    assert all(set(error) == {"loc", "type"} for error in body["data"]["errors"])


@pytest.mark.parametrize("number", ["Infinity", "-Infinity"])
def test_nonfinite_season_is_422_without_echoing_raw_json(rex_client, number):
    headers = login_headers(rex_client)
    marker = "test-sensitive-extra-field"
    response = rex_client.post(
        "/api/v1/subscribe",
        headers={**headers, "Content-Type": "application/json"},
        content='{"tmdbid":"1399","season":' + number + ',"password":"' + marker + '"}',
    )
    assert response.status_code == 422
    body = response.json()
    assert body["success"] is False
    assert body["code"] == "rex.validation"
    assert body["data"]["errors"] == [{"loc": ["body", "season"], "type": "value_error"}]
    assert number not in response.text
    assert marker not in response.text


@pytest.mark.parametrize("method", ["get", "delete"])
@pytest.mark.parametrize("season", ["-1", "invalid-value"])
def test_invalid_query_season_is_422(rex_client, method, season):
    headers = login_headers(rex_client)
    response = getattr(rex_client, method)("/api/v1/subscribe/media/tmdb:1399?season=" + season, headers=headers)
    assert response.status_code == 422
    assert response.json()["success"] is False
    assert response.json()["code"] == "rex.validation"
    assert "invalid-value" not in response.text


@pytest.mark.parametrize("season_field", ["season", "season_number", "seasonNumber", "season_num", "seasonNum", "seasonNo"])
@pytest.mark.parametrize("season", [0, "0"])
def test_special_season_reaches_subscription_job(rex_client, monkeypatch, season_field, season):
    headers = login_headers(rex_client)
    job = AsyncMock()
    monkeypatch.setattr(canonical, "ensure_sub_job", job)

    response = rex_client.post("/api/v1/subscribe", headers=headers, json={"tmdbid": "1399", "type": "电视剧", season_field: season})

    assert response.status_code == 200
    assert response.json()["success"] is True
    job.assert_called_once()
    payload, tmdb_id, selected_season = job.call_args.args
    assert (payload.season, tmdb_id, selected_season) == (0, 1399, 0)


def test_special_season_delete_preserves_zero_in_job(rex_client, monkeypatch):
    headers = login_headers(rex_client)
    job = AsyncMock()
    monkeypatch.setattr(canonical, "ensure_unsub_job", job)

    response = rex_client.delete("/api/v1/subscribe/media/tmdb:1399?season=0", headers=headers)

    assert response.status_code == 200
    assert response.json()["success"] is True
    job.assert_called_once_with(1399, 0)


@pytest.mark.parametrize("season, subscribed", [(0, True), (1, False), (None, True)])
def test_special_season_is_not_a_full_season_subscription(rex_client, rex_env, season, subscribed):
    headers = login_headers(rex_client)
    rex_env.cache[1399]["selected_seasons"] = [0]
    query = "" if season is None else f"?season={season}"

    response = rex_client.get("/api/v1/subscribe/media/tmdb:1399" + query, headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert (body["data"] is not None) is subscribed
    assert body["meta"]["status"] == ("subscribed" if subscribed else "not_subscribed")


@pytest.mark.parametrize("season, subscribed", [(1, False), (2, True), (3, True), (4, True), (None, True)])
def test_partial_season_subscription_returns_native_subscribed_item(rex_client, rex_env, season, subscribed):
    headers = login_headers(rex_client)
    rex_env.cache[1399]["selected_seasons"] = [2, 3, 4]
    query = "" if season is None else f"?season={season}"

    response = rex_client.get("/api/v1/subscribe/media/tmdb:1399" + query, headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert (body["data"] is not None) is subscribed
    assert body["meta"]["status"] == ("subscribed" if subscribed else "not_subscribed")
    if subscribed:
        assert type(body["data"]["id"]) is int
        assert body["data"]["tmdbid"] == 1399


def test_upstream_login_rejection_is_failure(rex_client, rex_env):
    rex_env.login.side_effect = None
    rex_env.login.return_value = False
    response = rex_client.post("/api/v1/login/access-token", data={"username": "sample-user", "password": "test-only-password"})
    assert response.status_code == 401
    body = response.json()
    assert body["success"] is False
    assert body["code"] == "MEDIAHELP_LOGIN_FAILED"
    assert "access_token" not in body


def _comparable(response):
    body = response.json()
    body.pop("trace_id", None)
    headers = {key: value for key, value in response.headers.items() if key.lower() not in {"x-trace-id", "content-length"}}
    return response.status_code, headers, list(body), body


def test_wrong_username_and_wrong_password_get_identical_responses(rex_client, rex_env):
    rex_env.login.side_effect = None
    rex_env.login.return_value = False

    wrong_password = rex_client.post("/api/v1/login/access-token", data={"username": "sample-user", "password": "wrong-password"})
    wrong_username = rex_client.post("/api/v1/login/access-token", data={"username": "another-user", "password": "wrong-password"})

    assert _comparable(wrong_username) == _comparable(wrong_password)
    assert wrong_username.status_code == 401
    assert wrong_username.json()["success"] is False
    assert wrong_username.json()["code"] == "MEDIAHELP_LOGIN_FAILED"
    # 两次都请求了 MediaHelp：用户名错不再少一次上游请求（耗时上也区分不出来）
    assert rex_env.login.await_count == 2


def test_locked_source_gets_429_whatever_username_it_sends(rex_client, rex_env):
    rex_env.login.side_effect = None
    rex_env.login.return_value = False
    form = {"username": "sample-user", "password": "test-only-password"}
    assert [rex_client.post("/api/v1/login/access-token", data=form).status_code for _ in range(5)] == [401] * 5

    for username in ("sample-user", "another-user"):
        response = rex_client.post("/api/v1/login/access-token", data={"username": username, "password": "test-only-password"})
        assert response.status_code == 429
        assert int(response.headers["Retry-After"]) > 0
        assert response.json()["success"] is False
        assert response.json()["code"] == "LOGIN_RATE_LIMITED"
    assert rex_env.login.await_count == 5


def test_wrong_rex_username_attempts_count_toward_the_lock(rex_client, rex_env):
    # MediaHelp 接受了这个账号密码，但不是绑定的用户名：照样算一次失败
    form = {"username": "another-user", "password": "test-only-password"}
    assert [rex_client.post("/api/v1/login/access-token", data=form).status_code for _ in range(5)] == [401] * 5

    response = rex_client.post("/api/v1/login/access-token", data={"username": "sample-user", "password": "test-only-password"})
    assert response.status_code == 429
    assert rex_env.login.await_count == 5
    rex_env.save.assert_not_awaited()


@pytest.mark.parametrize(
    "method,path,kwargs",
    [
        ("post", "/api/v1/login/access-token", {"data": {"username": "sample-user", "password": "test-only-password"}}),
        ("get", "/api/v1/subscribe/user/sample-user", {}),
        ("get", "/api/v1/subscribe/media/tmdb:1399", {}),
        ("post", "/api/v1/subscribe", {"json": {"tmdbid": "1399"}}),
        ("post", "/api/v1/subscribe/", {"json": {"tmdbid": "1399"}}),
        ("delete", "/api/v1/subscribe/media/tmdb:1399", {}),
    ],
)
def test_disabled_bridge_rejects_every_entry(rex_client, rex_env, monkeypatch, method, path, kwargs):
    monkeypatch.setattr(route_dependencies, "get_forward_bridge_enabled", lambda: False)
    response = getattr(rex_client, method)(path, **kwargs)
    assert response.status_code == 503
    assert response.json()["success"] is False
    rex_env.login.assert_not_awaited()


def test_session_write_failure_never_reports_login_success(rex_client, rex_env, monkeypatch):
    monkeypatch.setattr(rex_env.kv, "set_json", AsyncMock(side_effect=OSError("test KV write unavailable")))
    response = rex_client.post("/api/v1/login/access-token", data={"username": "sample-user", "password": "test-only-password"})
    assert response.status_code == 503
    assert response.json()["success"] is False
    assert "access_token" not in response.json()
    assert "test KV write unavailable" not in response.text
    rex_env.login.assert_awaited_once()
    assert rex_env.upstream.token == "updated-upstream-token"


def test_sqlite_write_failure_never_returns_http_login_success(rex_client, rex_env, monkeypatch):
    def unavailable_pool():
        raise sqlite3.OperationalError("test-only SQLite failure details")

    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(KV_STORE_BACKEND="sqlite"))
    monkeypatch.setattr(auth, "get_kv_store_async", AsyncSQLiteKVStore)
    monkeypatch.setattr(persist_cache, "_get_pool", unavailable_pool)
    rex_env.service.sessions = RexSessions()
    response = rex_client.post("/api/v1/login/access-token", data={"username": "sample-user", "password": "test-only-password"})

    assert response.status_code == 503
    assert response.json()["success"] is False
    assert "access_token" not in response.json()
    assert "test-only SQLite failure details" not in response.text
    rex_env.login.assert_awaited_once()
    assert rex_env.upstream.token == "updated-upstream-token"


@pytest.mark.parametrize("username", ["another-user", ""])
def test_changed_runtime_identity_rejects_previous_bearer(rex_client, rex_env, username):
    headers = login_headers(rex_client)
    rex_env.service.runtime_username = lambda: username
    response = rex_client.get("/api/v1/subscribe/user/sample-user", headers=headers)
    assert response.status_code == 401
    assert response.json()["success"] is False
    assert response.headers["www-authenticate"] == "Bearer"


def test_unexpected_failure_has_fixed_message_and_logs_only_type(rex_env, monkeypatch):
    failure_log = Mock()
    monkeypatch.setattr(rex_routes.log, "fail", failure_log)
    with TestClient(build_rex_app(service=rex_env.service), raise_server_exceptions=False) as client:
        headers = login_headers(client)
        marker = "test-only-private-exception-value"
        monkeypatch.setattr(canonical, "refresh_sub_cache", AsyncMock(side_effect=LookupError(marker)))
        response = client.get("/api/v1/subscribe/user/sample-user", headers=headers)
    assert response.status_code == 500
    assert response.json()["success"] is False
    assert response.json()["message"] == "internal server error"
    assert response.json()["code"] == "rex.internal"
    assert marker not in response.text
    failure_log.assert_called_once_with("Rex 请求失败：请检查服务日志后重试。", error_type="LookupError")


@pytest.mark.parametrize("authorization", ["Basic test-only", "Bearer", "Bearer a b", "", "Bearer forward-mediahelp-bridge"])
def test_invalid_authorization_is_401(rex_client, authorization):
    response = rex_client.get("/api/v1/subscribe/user/sample-user", headers={"Authorization": authorization})
    assert response.status_code == 401
    assert response.json()["success"] is False
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "method,path,kwargs",
    [
        ("get", "/api/v1/subscribe/user/sample-user", {}),
        ("get", "/api/v1/subscribe/media/tmdb:1399", {}),
        ("post", "/api/v1/subscribe", {"json": {"tmdbid": "1399"}}),
        ("post", "/api/v1/subscribe/", {"json": {"tmdbid": "1399"}}),
        ("delete", "/api/v1/subscribe/media/tmdb:1399", {}),
    ],
)
def test_every_subscription_route_requires_bearer(rex_client, method, path, kwargs):
    response = getattr(rex_client, method)(path, **kwargs)
    assert response.status_code == 401
    assert response.json()["success"] is False
    assert response.headers["www-authenticate"] == "Bearer"


def test_http_exception_filters_unsafe_headers_and_nontext_detail(rex_env):
    app = build_rex_app(service=rex_env.service)

    @app.get("/test-http-error")
    async def http_error():
        raise HTTPException(
            429,
            {"private": "test-sensitive-http-detail"},
            headers={"WWW-Authenticate": "Bearer", "Retry-After": "5", "X-Trace-Id": "test-trace", "X-Private": "test-private", "Set-Cookie": "secret"},
        )

    with TestClient(app) as client:
        response = client.get("/test-http-error")
    assert response.status_code == 429
    assert response.json()["success"] is False
    assert response.json()["message"] == "request rejected"
    assert response.json()["code"] == "rex.http.429"
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["retry-after"] == "5"
    assert response.headers["x-trace-id"] == "test-trace"
    assert "x-private" not in response.headers
    assert "set-cookie" not in response.headers
    assert "test-sensitive-http-detail" not in response.text


@pytest.mark.parametrize("method,path,status_code", [("get", "/unknown", 404), ("get", "/api/v1/subscribe", 405)])
def test_routing_errors_use_rex_envelope(rex_client, method, path, status_code):
    response = getattr(rex_client, method)(path)
    assert response.status_code == status_code
    assert response.json()["success"] is False
    assert response.json()["code"] == f"rex.http.{status_code}"


def test_route_renewal_keeps_bearer_and_expired_session_requires_new_login(rex_client, rex_env, monkeypatch):
    now = [1000.0]
    policy = [True]
    rex_env.sessions.now = lambda: now[0]
    monkeypatch.setattr(rex_service, "session_auto_renew", lambda: policy[0])
    headers = login_headers(rex_client)
    now[0] = 1040.0
    assert rex_client.get("/api/v1/subscribe/user/sample-user", headers=headers).status_code == 200
    policy[0] = False
    now[0] = 1061.0
    assert rex_client.get("/api/v1/subscribe/user/sample-user", headers=headers).status_code == 200
    now[0] = 1100.0
    expired = rex_client.get("/api/v1/subscribe/user/sample-user", headers=headers)
    assert expired.status_code == 401
    assert expired.headers["WWW-Authenticate"] == "Bearer"
    rex_env.login.assert_awaited_once()
    replacement = login_headers(rex_client)
    assert replacement != headers
    assert rex_client.get("/api/v1/subscribe/user/sample-user", headers=replacement).status_code == 200
