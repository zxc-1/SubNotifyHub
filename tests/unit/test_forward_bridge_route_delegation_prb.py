import asyncio
from unittest.mock import AsyncMock, MagicMock

from forward_bridge import endpoints, routes
from forward_bridge.models import ForwardSubscribePayload
from tests.helpers.mediahelp_login import patch_mediahelp_login


def run_async(coro):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _patch_login_route_dependencies(monkeypatch):
    monkeypatch.setattr(routes, "get_mediahelp_base", lambda: "http://mediahelp.local")
    patch_mediahelp_login(monkeypatch, AsyncMock(return_value=True))
    monkeypatch.setattr(routes, "notify_mediahelp", AsyncMock(return_value=None))
    monkeypatch.setattr(routes.asyncio, "to_thread", AsyncMock(return_value=None))
    monkeypatch.setattr(routes, "refresh_sub_cache", AsyncMock(return_value=None))


def _patch_subscribe_list_dependencies(monkeypatch):
    monkeypatch.setattr(routes, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(routes, "get_subscriptions_snapshot", lambda: {})


def _patch_background_job_dispatch_dependencies(monkeypatch):
    seen = {}
    marker_task = object()

    monkeypatch.setattr(routes._STATE, "pending_active", lambda *args, **kwargs: False)
    monkeypatch.setattr(routes._STATE, "task_kind", lambda *args, **kwargs: None)
    monkeypatch.setattr(routes._STATE, "mark_pending", AsyncMock(return_value=None))
    monkeypatch.setattr(routes._STATE, "claim_pending", AsyncMock(return_value=True), raising=False)
    monkeypatch.setattr(routes._STATE, "register_task", AsyncMock(return_value=None))
    monkeypatch.setattr(routes._STATE, "cancel_task", AsyncMock(return_value=None))
    monkeypatch.setattr(routes._STATE, "clear_pending", AsyncMock(return_value=None))

    def _fake_create_task_logged(coro, *, name, log):
        seen["task_name"] = name
        seen["task_log"] = log
        coro.close()
        return marker_task

    monkeypatch.setattr(routes, "create_task_logged", _fake_create_task_logged)
    return seen, marker_task


class _ConcurrentClaimState:
    def __init__(self) -> None:
        self.mark_calls = 0
        self.claimed = False
        self.registered: list[tuple[tuple[int, int | None], str, object]] = []
        self._release: asyncio.Event | None = None

    def _event(self) -> asyncio.Event:
        if self._release is None:
            self._release = asyncio.Event()
        return self._release

    def pending_active(self, *_args, **_kwargs) -> bool:
        return False

    def key(self, tmdb_id: int, season: int | None, media_type: str = ""):
        return (int(tmdb_id), season, media_type) if media_type else (int(tmdb_id), season)

    def task_kind(self, *_args, **_kwargs):
        return None

    async def mark_pending(self, *_args, **_kwargs) -> None:
        self.mark_calls += 1
        event = self._event()
        if self.mark_calls >= 2:
            event.set()
        await asyncio.wait_for(event.wait(), timeout=1)

    async def claim_pending(self, *_args, **_kwargs) -> bool:
        if self.claimed:
            return False
        self.claimed = True
        return True

    async def register_task(self, key, kind, task) -> None:
        self.registered.append((key, kind, task))

    async def cancel_task(self, *_args, **_kwargs) -> None:
        return None

    async def clear_pending(self, *_args, **_kwargs) -> None:
        return None


def test_login_access_token_delegates_to_canonical_handler(monkeypatch):
    _patch_login_route_dependencies(monkeypatch)
    request = MagicMock()
    request.form = AsyncMock(return_value={"username": "demo", "password": "secret"})
    sentinel = object()
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_login_access_token", handler, raising=False)

    result = run_async(routes.login_access_token(request))

    assert result is sentinel
    handler.assert_awaited_once_with(request)


def test_handle_login_access_token_ignores_refresh_cache_runtime_error(monkeypatch):
    _patch_login_route_dependencies(monkeypatch)
    request = MagicMock()
    request.form = AsyncMock(return_value={"username": "demo", "password": "secret"})

    async def refresh_raises(*_args, **_kwargs):
        raise RuntimeError("refresh cache backend unavailable")

    monkeypatch.setattr(routes, "refresh_sub_cache", refresh_raises)

    response = run_async(routes.handle_login_access_token(request))

    assert response.status_code == 200


def test_handle_login_access_token_ignores_success_notify_runtime_error(monkeypatch):
    _patch_login_route_dependencies(monkeypatch)
    request = MagicMock()
    request.form = AsyncMock(return_value={"username": "demo", "password": "secret"})
    refresh_mock = AsyncMock(return_value=None)

    async def notify_raises(event, _payload):
        assert event == "mediahelp_login_success"
        raise RuntimeError("notify backend unavailable")

    monkeypatch.setattr(routes, "notify_mediahelp", notify_raises)
    monkeypatch.setattr(routes, "refresh_sub_cache", refresh_mock)

    response = run_async(routes.handle_login_access_token(request))

    assert response.status_code == 200
    assert b"forward-mediahelp-bridge" in response.body
    refresh_mock.assert_awaited_once_with(force=True)


def test_handle_login_access_token_does_not_report_token_persisted_when_helper_returns_false(monkeypatch):
    _patch_login_route_dependencies(monkeypatch)
    request = MagicMock()
    request.form = AsyncMock(return_value={"username": "demo", "password": "secret"})
    monkeypatch.setattr(routes.asyncio, "to_thread", AsyncMock(return_value=False))

    class _Entry:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    class _BizRecorder:
        def __init__(self) -> None:
            self.ok_messages: list[str] = []
            self.warn_messages: list[str] = []

        def entry(self, **_kwargs):
            return _Entry()

        def step(self, *_args, **_kwargs) -> None:
            return None

        def ok(self, message, *args, **_kwargs) -> None:
            self.ok_messages.append(message % args if args else str(message))

        def warn(self, message, *args, **_kwargs) -> None:
            self.warn_messages.append(message % args if args else str(message))

        def warn_once(self, message, **_kwargs) -> None:
            self.warn_messages.append(str(message))

        def fail(self, *_args, **_kwargs) -> None:
            return None

    biz = _BizRecorder()
    monkeypatch.setattr(routes, "biz", biz)

    response = run_async(routes.handle_login_access_token(request))

    assert response.status_code == 200
    assert not any("token 已持久化" in message for message in biz.ok_messages)
    assert any("token 持久化失败" in message for message in biz.warn_messages)


def test_handle_login_access_token_ignores_failed_notify_runtime_error(monkeypatch):
    _patch_login_route_dependencies(monkeypatch)
    request = MagicMock()
    request.form = AsyncMock(return_value={"username": "demo", "password": "bad-secret"})

    async def notify_raises(event, _payload):
        assert event == "mediahelp_login_failed"
        raise RuntimeError("notify backend unavailable")

    patch_mediahelp_login(monkeypatch, AsyncMock(return_value=False))
    monkeypatch.setattr(routes, "notify_mediahelp", notify_raises)

    response = run_async(routes.handle_login_access_token(request))

    assert response.status_code == 401
    assert b"MEDIAHELP_LOGIN_FAILED" in response.body


def test_forward_user_subscribe_list_delegates_to_canonical_handler(monkeypatch):
    _patch_subscribe_list_dependencies(monkeypatch)
    sentinel = object()
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_forward_user_subscribe_list", handler, raising=False)

    result = run_async(routes.forward_user_subscribe_list("demo-user", refresh=True))

    assert result is sentinel
    handler.assert_awaited_once_with("demo-user", refresh=True)


def test_forward_user_subscribe_list_skips_malformed_snapshot_tmdb_key(monkeypatch):
    monkeypatch.setattr(routes, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(
        routes,
        "get_subscriptions_snapshot",
        lambda: {
            "bad-tmdb": {"name": "bad", "uuid": "bad-uuid", "cron": "* * * * *"},
            42: {"name": "valid", "uuid": "valid-uuid", "cron": "0 0 * * *", "selected_seasons": [1]},
        },
    )

    result = run_async(routes.handle_forward_user_subscribe_list("demo", refresh=True))

    assert result["ok"] is True
    assert result["data"]["items"] == [
        {
            "tmdb_id": 42,
            "media_type": "",
            "name": "valid",
            "uuid": "valid-uuid",
            "cron": "0 0 * * *",
            "selected_seasons": [1],
            "full_season": False,
        }
    ]


def test_handle_forward_user_subscribe_list_falls_back_to_cached_snapshot_when_refresh_sub_cache_raises(monkeypatch):
    async def refresh_raises(*_args, **_kwargs):
        raise RuntimeError("refresh backend unavailable")

    monkeypatch.setattr(routes, "refresh_sub_cache", refresh_raises)
    monkeypatch.setattr(
        routes,
        "get_subscriptions_snapshot",
        lambda: {
            42: {"name": "cached", "uuid": "cached-uuid", "cron": "0 0 * * *", "selected_seasons": [2]},
        },
    )

    result = run_async(routes.handle_forward_user_subscribe_list("demo", refresh=True))

    assert result["ok"] is True
    assert result["data"]["items"] == [
        {
            "tmdb_id": 42,
            "media_type": "",
            "name": "cached",
            "uuid": "cached-uuid",
            "cron": "0 0 * * *",
            "selected_seasons": [2],
            "full_season": False,
        }
    ]


def test_forward_subscribe_delegates_to_canonical_handler(monkeypatch):
    payload = ForwardSubscribePayload(tmdbid="-1")
    sentinel = object()
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_forward_subscribe", handler, raising=False)

    result = run_async(routes.forward_subscribe(payload))

    assert result is sentinel
    handler.assert_awaited_once_with(payload)


def test_forward_unsubscribe_delegates_to_canonical_handler(monkeypatch):
    payload = ForwardSubscribePayload(tmdbid="invalid-tmdbid")
    sentinel = object()
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_forward_unsubscribe", handler, raising=False)

    result = run_async(routes.forward_unsubscribe(payload))

    assert result is sentinel
    handler.assert_awaited_once_with(payload)


def test_forward_unsubscribe_by_mediaid_delegates_to_canonical_handler(monkeypatch):
    sentinel = object()
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_forward_unsubscribe_by_mediaid", handler, raising=False)

    result = run_async(routes.forward_unsubscribe_by_mediaid("bad-mediaid", season=2))

    assert result is sentinel
    handler.assert_awaited_once_with("bad-mediaid", season=2)


def test_forward_subscribe_status_delegates_to_canonical_handler(monkeypatch):
    sentinel = object()
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_forward_subscribe_status", handler, raising=False)

    result = run_async(routes.forward_subscribe_status("bad-mediaid", season=1, refresh=True))

    assert result is sentinel
    handler.assert_awaited_once_with("bad-mediaid", season=1, refresh=True)


def test_handle_forward_subscribe_returns_accepted_when_pending_refresh_runtime_error(monkeypatch):
    payload = ForwardSubscribePayload(tmdbid="123", season=2)
    mark_pending = AsyncMock(side_effect=RuntimeError("pending store unavailable"))

    monkeypatch.setattr(routes._STATE, "pending_active", lambda *args, **kwargs: True)
    monkeypatch.setattr(routes._STATE, "task_kind", lambda *args, **kwargs: "sub")
    monkeypatch.setattr(routes._STATE, "mark_pending", mark_pending)

    result = run_async(routes.handle_forward_subscribe(payload))

    assert result["ok"] is True
    assert result["message"] == "accepted"
    mark_pending.assert_awaited_once_with((123, 2, "tv"), "sub")


def test_handle_forward_subscribe_dispatches_when_initial_claim_pending_runtime_error(monkeypatch):
    seen, marker_task = _patch_background_job_dispatch_dependencies(monkeypatch)
    payload = ForwardSubscribePayload(tmdbid="123", season=2)
    claim_pending = AsyncMock(side_effect=RuntimeError("pending store unavailable"))
    job = AsyncMock(return_value=None)

    monkeypatch.setattr(routes._STATE, "claim_pending", claim_pending, raising=False)
    monkeypatch.setattr(routes, "ensure_sub_job", job, raising=False)

    result = run_async(routes.handle_forward_subscribe(payload))

    assert result["ok"] is True
    assert result["message"] == "accepted"
    claim_pending.assert_awaited_once_with((123, 2, "tv"), "sub")
    job.assert_called_once_with(payload, 123, 2)
    assert seen["task_name"] == "forward_bg_sub:123:2"
    routes._STATE.register_task.assert_awaited_once()
    assert routes._STATE.register_task.await_args.args[2] is marker_task


def test_handle_forward_subscribe_dispatches_when_reverse_cancel_runtime_error(monkeypatch):
    seen, marker_task = _patch_background_job_dispatch_dependencies(monkeypatch)
    payload = ForwardSubscribePayload(tmdbid="123", season=2)
    cancel_task = AsyncMock(side_effect=RuntimeError("cancel failed"))
    job = AsyncMock(return_value=None)

    monkeypatch.setattr(routes._STATE, "task_kind", lambda *args, **kwargs: "unsub")
    monkeypatch.setattr(routes._STATE, "cancel_task", cancel_task)
    monkeypatch.setattr(routes, "ensure_sub_job", job, raising=False)

    result = run_async(routes.handle_forward_subscribe(payload))

    assert result["ok"] is True
    assert result["message"] == "accepted"
    cancel_task.assert_awaited_once_with((123, 2, "tv"))
    job.assert_called_once_with(payload, 123, 2)
    assert seen["task_name"] == "forward_bg_sub:123:2"
    routes._STATE.register_task.assert_awaited_once()
    assert routes._STATE.register_task.await_args.args[2] is marker_task


def test_handle_forward_subscribe_dispatches_via_routes_job_facade(monkeypatch):
    seen, marker_task = _patch_background_job_dispatch_dependencies(monkeypatch)
    payload = ForwardSubscribePayload(tmdbid="123", season=2)
    job = AsyncMock(return_value=None)
    monkeypatch.setattr(routes, "ensure_sub_job", job, raising=False)

    result = run_async(routes.handle_forward_subscribe(payload))

    assert result["ok"] is True
    assert result["message"] == "accepted"
    job.assert_called_once_with(payload, 123, 2)
    assert seen["task_name"] == "forward_bg_sub:123:2"
    routes._STATE.register_task.assert_awaited_once()
    assert routes._STATE.register_task.await_args.args[2] is marker_task


def test_concurrent_forward_subscribe_claims_pending_once(monkeypatch):
    async def _go() -> None:
        state = _ConcurrentClaimState()
        created: list[str] = []

        async def _job(*_args, **_kwargs) -> None:
            return None

        def _create_task_logged(coro, *, name, log):  # noqa: ARG001
            created.append(name)
            coro.close()
            return object()

        monkeypatch.setattr(routes, "_STATE", state)
        monkeypatch.setattr(routes, "ensure_sub_job", _job, raising=False)
        monkeypatch.setattr(routes, "create_task_logged", _create_task_logged)

        payload = ForwardSubscribePayload(tmdbid="123", season=2)
        first, second = await asyncio.gather(
            routes.handle_forward_subscribe(payload),
            routes.handle_forward_subscribe(payload),
        )

        assert first["ok"] is True
        assert second["ok"] is True
        assert created == ["forward_bg_sub:123:2"]
        assert len(state.registered) == 1

    run_async(_go())


def test_concurrent_forward_unsubscribe_claims_pending_once(monkeypatch):
    async def _go() -> None:
        state = _ConcurrentClaimState()
        created: list[str] = []

        async def _job(*_args, **_kwargs) -> None:
            return None

        def _create_task_logged(coro, *, name, log):  # noqa: ARG001
            created.append(name)
            coro.close()
            return object()

        monkeypatch.setattr(routes, "_STATE", state)
        monkeypatch.setattr(routes, "ensure_unsub_job", _job, raising=False)
        monkeypatch.setattr(routes, "create_task_logged", _create_task_logged)

        payload = ForwardSubscribePayload(tmdbid="321", season=1)
        first, second = await asyncio.gather(
            routes.handle_forward_unsubscribe(payload),
            routes.handle_forward_unsubscribe(payload),
        )

        assert first["ok"] is True
        assert second["ok"] is True
        assert created == ["forward_bg_unsub:321:1"]
        assert len(state.registered) == 1

    run_async(_go())


def test_later_reverse_unsubscribe_is_not_overwritten_by_earlier_subscribe_late_register(monkeypatch):
    async def _go() -> None:
        from forward_bridge.state import ForwardState

        state = ForwardState()
        state._ttl = lambda: 60.0
        state._max_age = lambda: 120.0
        key = state.key(2002, 2, "tv")
        earlier_claim_reached_persist = asyncio.Event()
        release_earlier_claim_persist = asyncio.Event()
        blocked_once = {"done": False}
        created: dict[str, asyncio.Task] = {}
        never = asyncio.Event()

        async def _persist_once_with_gate(*_args, **_kwargs) -> None:
            if not blocked_once["done"]:
                blocked_once["done"] = True
                earlier_claim_reached_persist.set()
                await asyncio.wait_for(release_earlier_claim_persist.wait(), timeout=1)

        async def _sub_job(*_args, **_kwargs) -> None:
            await never.wait()

        async def _unsub_job(*_args, **_kwargs) -> None:
            await never.wait()

        def _create_task_logged(coro, *, name, log):  # noqa: ARG001
            task = asyncio.create_task(coro, name=name)
            created[name] = task
            return task

        monkeypatch.setattr(state, "_persist_pending_best_effort", _persist_once_with_gate)
        monkeypatch.setattr(routes, "_STATE", state)
        monkeypatch.setattr(routes, "ensure_sub_job", _sub_job, raising=False)
        monkeypatch.setattr(routes, "ensure_unsub_job", _unsub_job, raising=False)
        monkeypatch.setattr(routes, "create_task_logged", _create_task_logged)

        payload = ForwardSubscribePayload(tmdbid="2002", season=2, name="Race Demo", type="tv")
        earlier_subscribe = asyncio.create_task(routes.handle_forward_subscribe(payload))
        try:
            await asyncio.wait_for(earlier_claim_reached_persist.wait(), timeout=1)

            later_unsubscribe_response = await routes.handle_forward_unsubscribe(payload)
            assert later_unsubscribe_response["ok"] is True
            assert state.task_kind(key) == "unsub"
            assert state.pending_active(key, kind="unsub") is True

            release_earlier_claim_persist.set()
            earlier_subscribe_response = await asyncio.wait_for(earlier_subscribe, timeout=1)
            await asyncio.sleep(0)

            final_kind = state.task_kind(key)
            final_unsub_pending = state.pending_active(key, kind="unsub")
            unsub_cancelled = created["forward_bg_unsub:2002:2"].cancelled()
            sub_cancelled = created["forward_bg_sub:2002:2"].cancelled()
        finally:
            release_earlier_claim_persist.set()
            if not earlier_subscribe.done():
                earlier_subscribe.cancel()
            for task in created.values():
                if not task.done():
                    task.cancel()
            await asyncio.gather(earlier_subscribe, *created.values(), return_exceptions=True)

        assert earlier_subscribe_response["ok"] is True
        assert final_kind == "unsub"
        assert final_unsub_pending is True
        assert unsub_cancelled is False
        assert sub_cancelled is True

    run_async(_go())


def test_handle_forward_unsubscribe_dispatches_via_routes_job_facade(monkeypatch):
    seen, marker_task = _patch_background_job_dispatch_dependencies(monkeypatch)
    payload = ForwardSubscribePayload(tmdbid="321", season=1)
    job = AsyncMock(return_value=None)
    monkeypatch.setattr(routes, "ensure_unsub_job", job, raising=False)

    result = run_async(routes.handle_forward_unsubscribe(payload))

    assert result["ok"] is True
    assert result["message"] == "accepted"
    job.assert_called_once_with(321, 1, "")
    assert seen["task_name"] == "forward_bg_unsub:321:1"
    routes._STATE.register_task.assert_awaited_once()
    assert routes._STATE.register_task.await_args.args[2] is marker_task


def test_forward_unsubscribe_rejects_negative_or_unparseable_season(monkeypatch):
    _patch_background_job_dispatch_dependencies(monkeypatch)
    job = AsyncMock(return_value=None)
    monkeypatch.setattr(routes, "ensure_unsub_job", job, raising=False)

    for raw_season in ("-1", "not-a-season"):
        payload = ForwardSubscribePayload.model_construct(tmdbid="321", season=raw_season)

        result = run_async(routes.handle_forward_unsubscribe(payload))

        assert getattr(result, "status_code", None) == 422
        assert b"INVALID_SEASON" in result.body

    job.assert_not_called()
    routes._STATE.register_task.assert_not_awaited()


def test_handle_forward_unsubscribe_returns_error_when_task_creation_fails(monkeypatch):
    payload = ForwardSubscribePayload(tmdbid="321", season=1)
    clear_pending = AsyncMock(return_value=None)

    monkeypatch.setattr(routes._STATE, "pending_active", lambda *args, **kwargs: False)
    monkeypatch.setattr(routes._STATE, "task_kind", lambda *args, **kwargs: None)
    monkeypatch.setattr(routes._STATE, "mark_pending", AsyncMock(return_value=None))
    monkeypatch.setattr(routes._STATE, "claim_pending", AsyncMock(return_value=True), raising=False)
    monkeypatch.setattr(routes._STATE, "register_task", AsyncMock(return_value=None))
    monkeypatch.setattr(routes._STATE, "cancel_task", AsyncMock(return_value=None))
    monkeypatch.setattr(routes._STATE, "clear_pending", clear_pending)
    monkeypatch.setattr(
        routes,
        "create_task_logged",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("unsubscribe scheduling exploded")),
    )

    result = run_async(routes.handle_forward_unsubscribe(payload))

    assert result.status_code == 500
    body = result.body.decode("utf-8")
    assert "forward.bridge.unsubscribe_task_failed" in body
    assert "unsubscribe scheduling exploded" in body
    clear_pending.assert_awaited_once_with((321, 1))
    routes._STATE.register_task.assert_not_awaited()


def test_concurrent_forward_unsubscribe_by_mediaid_claims_pending_once(monkeypatch):
    async def _go() -> None:
        state = _ConcurrentClaimState()
        created: list[str] = []

        async def _job(*_args, **_kwargs) -> None:
            return None

        def _create_task_logged(coro, *, name, log):  # noqa: ARG001
            created.append(name)
            coro.close()
            return object()

        monkeypatch.setattr(routes, "_STATE", state)
        monkeypatch.setattr(routes, "ensure_unsub_job", _job, raising=False)
        monkeypatch.setattr(routes, "create_task_logged", _create_task_logged)

        first, second = await asyncio.gather(
            routes.handle_forward_unsubscribe_by_mediaid("tmdb:456", season=3),
            routes.handle_forward_unsubscribe_by_mediaid("tmdb:456", season=3),
        )

        assert first["ok"] is True
        assert second["ok"] is True
        assert created == ["forward_bg_unsub:456:3"]
        assert len(state.registered) == 1

    run_async(_go())


def test_handle_forward_unsubscribe_by_mediaid_dispatches_via_routes_job_facade(monkeypatch):
    seen, marker_task = _patch_background_job_dispatch_dependencies(monkeypatch)
    job = AsyncMock(return_value=None)
    monkeypatch.setattr(routes, "ensure_unsub_job", job, raising=False)

    result = run_async(routes.handle_forward_unsubscribe_by_mediaid("tmdb:456", season=3))

    assert result["ok"] is True
    assert result["message"] == "accepted"
    job.assert_called_once_with(456, 3)
    assert seen["task_name"] == "forward_bg_unsub:456:3"
    routes._STATE.register_task.assert_awaited_once()
    assert routes._STATE.register_task.await_args.args[2] is marker_task


def test_handle_forward_unsubscribe_by_mediaid_dispatches_when_claim_pending_runtime_error(monkeypatch):
    seen, marker_task = _patch_background_job_dispatch_dependencies(monkeypatch)
    claim_pending = AsyncMock(side_effect=RuntimeError("pending store unavailable"))
    monkeypatch.setattr(routes._STATE, "claim_pending", claim_pending, raising=False)
    job = AsyncMock(return_value=None)
    monkeypatch.setattr(routes, "ensure_unsub_job", job, raising=False)

    result = run_async(routes.handle_forward_unsubscribe_by_mediaid("tmdb:456", season=3))

    assert result["ok"] is True
    assert result["message"] == "accepted"
    claim_pending.assert_awaited_once_with((456, 3), "unsub")
    job.assert_called_once_with(456, 3)
    assert seen["task_name"] == "forward_bg_unsub:456:3"
    routes._STATE.register_task.assert_awaited_once()
    assert routes._STATE.register_task.await_args.args[2] is marker_task


def test_forward_unsubscribe_by_mediaid_rejects_negative_season(monkeypatch):
    _patch_background_job_dispatch_dependencies(monkeypatch)
    job = AsyncMock(return_value=None)
    monkeypatch.setattr(routes, "ensure_unsub_job", job, raising=False)

    for season in (-1, -2):
        result = run_async(routes.handle_forward_unsubscribe_by_mediaid("tmdb:456", season=season))

        assert getattr(result, "status_code", None) == 422
        assert b"INVALID_SEASON" in result.body

    job.assert_not_called()
    routes._STATE.register_task.assert_not_awaited()


class _FakeResponse:
    def __init__(self, status_code=200, text=""):
        self.status_code = status_code
        self.text = text

    async def aclose(self):
        return None


def test_mh_execute_subscription_uses_shared_execute_url_helper(monkeypatch):
    calls = []
    requested_urls = []

    def fake_build_subscription_execute_url(uuid: str) -> str:
        calls.append(uuid)
        return f"BUILT:{uuid}"

    async def fake_mh_request(method: str, url: str, **kwargs):
        requested_urls.append(url)
        return _FakeResponse(status_code=200, text='{"code":0,"message":"executed"}')

    monkeypatch.setattr(endpoints, "build_subscription_execute_url", fake_build_subscription_execute_url, raising=False)
    monkeypatch.setattr(endpoints, "mh_request", fake_mh_request)
    monkeypatch.setattr(endpoints, "safe_json", lambda *args, **kwargs: ({"code": 0, "message": "executed"}, None))
    monkeypatch.setattr(endpoints, "mh_abs_url", lambda path: f"ABS:{path}")

    ok, detail = run_async(endpoints.mh_execute_subscription("demo-uuid"))

    assert (ok, detail) == (True, "executed")
    assert calls == ["demo-uuid"]
    assert requested_urls == ["BUILT:demo-uuid"]
