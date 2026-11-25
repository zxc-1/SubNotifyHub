import asyncio
import json
from unittest.mock import AsyncMock

import pytest

import forward_bridge.state as state_module
from core.storage.blob_store import AsyncMemoryKVStore
from forward_bridge import routes, sub_cache
from forward_bridge.state import ForwardState
from rex_bridge.auth import RexBinding, RexSessions
from rex_bridge.models import RexSubscribePayload
from rex_bridge.service import RexService


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["sub", "unsub"])
@pytest.mark.parametrize("outcome", ["success", "failure", "refresh_failure"])
async def test_rex_and_forward_share_pending_jobs_and_final_truth(monkeypatch, kind, outcome):
    kv = AsyncMemoryKVStore()
    state = ForwardState()
    cache = {} if kind == "sub" else {1399: {"name": "Sample", "media_type": "tv", "selected_seasons": [1, 2]}}
    monkeypatch.setattr(state_module, "get_kv_store_async", lambda: kv)
    monkeypatch.setattr(routes, "_STATE", state)
    monkeypatch.setattr(sub_cache, "SUB_CACHE", cache)
    monkeypatch.setattr(sub_cache, "get_enable_season_filter", lambda: True)
    monkeypatch.setattr(routes, "get_forward_bridge_debug", lambda: False)
    notify = AsyncMock()
    monkeypatch.setattr(routes, "notify_mediahelp", notify)
    binding = RexBinding("sample-user", "http://mediahelp.test")
    service = RexService(RexSessions(lambda: kv), binding=lambda: binding, runtime_username=lambda: binding.username)
    entered, release = asyncio.Event(), asyncio.Event()
    external_calls = []
    refresh_checks = []
    tasks = []
    original_create = routes.create_task_logged

    def track_task(coro, *, name, log):
        task = original_create(coro, name=name, log=log)
        tasks.append(task)
        return task

    async def subscribe_upstream(payload):
        external_calls.append((payload.tmdbid, payload.season, payload.type))
        entered.set()
        await release.wait()
        return outcome != "failure", "simulated upstream result"

    async def unsubscribe_upstream(tmdb_id, season, *, media_type=""):
        external_calls.append((tmdb_id, season))
        entered.set()
        await release.wait()
        return {"ok": outcome != "failure", "detail": "simulated upstream result"}

    async def refresh(*, force=False):
        if not force:
            return
        refresh_checks.append(state.pending_active((1399, 1), kind=kind))
        if outcome == "refresh_failure":
            raise OSError("test refresh unavailable")
        cache[1399] = {"name": "Sample", "media_type": "tv", "selected_seasons": [1] if kind == "sub" else [2]}

    monkeypatch.setattr(routes, "create_task_logged", track_task)
    monkeypatch.setattr(routes, "ensure_mediahelp_subscription_from_payload", subscribe_upstream)
    monkeypatch.setattr(routes, "unsubscribe_with_season", unsubscribe_upstream)
    monkeypatch.setattr(routes, "refresh_sub_cache", refresh)
    payload = RexSubscribePayload(tmdbid="1399", name="Sample", type="电视剧", season="1")
    await state.start()
    try:
        accepted = await service.subscribe(payload) if kind == "sub" else await service.unsubscribe("tmdb:1399", season=1)
        assert accepted.status_code == 200
        assert json.loads(accepted.body)["message"] == "accepted"
        assert json.loads(accepted.body)["success"] is True
        await asyncio.wait_for(entered.wait(), timeout=2)
        during = json.loads((await service.status("tmdb:1399", season=1)).body)
        assert (during["data"] is not None) == (kind == "sub")
        if kind == "sub":
            assert type(during["data"]["id"]) is int
            assert during["data"]["tmdbid"] == 1399
        assert during["meta"]["status"] == ("pending_subscribe" if kind == "sub" else "pending_unsubscribe")
        duplicate = (
            await routes.handle_forward_subscribe(payload.to_forward())
            if kind == "sub"
            else await routes.handle_forward_unsubscribe_by_mediaid("tmdb:1399", season=1)
        )
        assert duplicate["ok"] is True and duplicate["message"] == "accepted"
        assert len(tasks) == 1
        assert external_calls == ([("1399", 1, "tv")] if kind == "sub" else [(1399, 1)])
        release.set()
        await asyncio.wait_for(asyncio.gather(*tasks), timeout=2)
        after = json.loads((await service.status("tmdb:1399", season=1)).body)
        if outcome == "refresh_failure":
            assert state.pending_active((1399, 1), kind=kind)
            assert after["meta"]["status"] == during["meta"]["status"]
        else:
            assert not state.pending_active((1399, 1))
            expected_subscribed = (kind == "sub") if outcome == "success" else (kind == "unsub")
            assert (after["data"] is not None) == expected_subscribed
            legacy = await routes.handle_forward_subscribe_status("tmdb:1399", season=1)
            assert legacy["data"]["subscribed"] is expected_subscribed
        if outcome == "failure":
            expected_event = "forward_subscribe_failed" if kind == "sub" else "forward_unsubscribe_failed"
            notify.assert_awaited_once_with(expected_event, {"tmdb_id": 1399, "season": 1, "detail": "simulated upstream result"})
            assert refresh_checks == []
        else:
            notify.assert_not_awaited()
            assert refresh_checks == [True]
        if kind == "unsub":
            assert json.loads((await service.status("tmdb:1399", season=2)).body)["data"] is not None
    finally:
        release.set()
        await state.shutdown()
