from __future__ import annotations

import asyncio
import multiprocessing
from pathlib import Path

import pytest


def _process_guard(root: str, queue, release) -> None:
    from forward_bridge.subscription_coordination import coordination_guard

    async def run() -> None:
        async with coordination_guard("subscription", "tv-42", root=Path(root)):
            queue.put("locked")
            while not release.is_set():
                await asyncio.sleep(0.01)

    asyncio.run(run())


@pytest.mark.asyncio
async def test_shared_process_guard_times_out_and_cancel_does_not_leak(tmp_path: Path) -> None:
    from forward_bridge.subscription_coordination import coordination_guard
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable

    ctx = multiprocessing.get_context("spawn")
    queue, release = ctx.Queue(), ctx.Event()
    process = ctx.Process(target=_process_guard, args=(str(tmp_path), queue, release))
    process.start()
    try:
        assert await asyncio.to_thread(queue.get, True, 15) == "locked"
        with pytest.raises(SubscriptionStateUnavailable, match="lock_unavailable"):
            async with coordination_guard("subscription", "tv-42", root=tmp_path, timeout=0.05):
                pytest.fail("cross-process lock was bypassed")
        waiter = asyncio.create_task(_cancelled_wait(tmp_path))
        await asyncio.sleep(0.03)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
    finally:
        release.set()
        await asyncio.to_thread(process.join, 15)
        if process.is_alive():
            process.terminate()
            process.join()
    assert process.exitcode == 0
    async with coordination_guard("subscription", "tv-42", root=tmp_path, timeout=1):
        pass


async def _cancelled_wait(root: Path) -> None:
    from forward_bridge.subscription_coordination import coordination_guard

    async with coordination_guard("subscription", "tv-42", root=root):
        pytest.fail("cancelled waiter acquired held lock")


@pytest.mark.asyncio
async def test_guard_storage_failure_is_closed(tmp_path: Path) -> None:
    from forward_bridge.subscription_coordination import coordination_guard
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable

    root = tmp_path / "file"
    root.write_text("not a directory")
    with pytest.raises(SubscriptionStateUnavailable, match="lock_unavailable"):
        async with coordination_guard("subscription", "tv-42", root=root):
            pytest.fail("storage failure bypassed guard")


def test_receipt_expiry_preserves_uncertain_intent(tmp_path: Path, monkeypatch) -> None:
    from forward_bridge import subscription_receipts as receipts

    monkeypatch.setattr(receipts, "coordination_root", lambda: tmp_path)
    receipts.begin_create("tv", 42)
    assert receipts.load_state("tv", 42)["state"] == "uncertain"
    receipts.confirm_subscription("tv", 42, "uuid-tv", [1])
    assert receipts.receipt_entry(receipts.load_state("tv", 42))["uuid"] == "uuid-tv"
    monkeypatch.setattr(receipts.time, "time", lambda: 10**12)
    state = receipts.load_state("tv", 42)
    assert state["state"] == "confirmed"
    assert receipts.receipt_entry(state) is None
    receipts.clear_state("tv", 42)
    assert receipts.load_state("tv", 42) is None


@pytest.fixture
def remote_workflow(monkeypatch, tmp_path):
    import copy

    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import sub_cache, sub_ops, subscription_coordination, subscription_receipts
    from forward_bridge import subscription_workflow as workflow
    from forward_bridge.models import ForwardSubscribePayload
    from forward_bridge.subscription_events import SubscriptionEvents

    remote, calls, events = {}, [], []
    monkeypatch.setattr(subscription_coordination, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(subscription_receipts, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)
    monkeypatch.setattr(sub_cache, "SUB_CACHE_INSTANCE_KEY", "")
    monkeypatch.setattr(workflow, "get_enable_season_filter", lambda: True)
    sub_cache.SUB_CACHE.clear()

    async def listing(*, strict=False):
        return copy.deepcopy(list(remote.values()))

    async def request(method, url, **kwargs):
        calls.append((method, kwargs.get("json")))
        await __import__("asyncio").sleep(0.01)
        return _apply_remote_request(method, url, kwargs, remote)

    async def meta(*args, **kwargs):
        return {"id": 42, "name": "Demo", "poster_path": "/demo.jpg"}

    async def defaults():
        return {}

    async def execute(*args, **kwargs):
        return True, "ok"

    async def notify(*args, **kwargs):
        pass

    async def success(self, event, payload, **kwargs):
        events.append(event)

    async def failure(self, event, payload, **kwargs):
        events.append(event)

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    monkeypatch.setattr(gateway, "mh_request_json", request)
    monkeypatch.setattr(sub_ops, "mh_request_json", request)
    monkeypatch.setattr(gateway, "mh_get_defaults", defaults)
    monkeypatch.setattr(gateway, "mh_search_media_by_name", meta)
    monkeypatch.setattr(gateway, "fetch_tmdb_by_id", meta)
    monkeypatch.setattr(gateway, "mh_execute_subscription", execute)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", notify)
    monkeypatch.setattr(SubscriptionEvents, "emit_success", success)
    monkeypatch.setattr(SubscriptionEvents, "emit_failure", failure)

    def payload(season=1, media_type="tv"):
        return ForwardSubscribePayload(tmdbid="42", name="Demo", type=media_type, season=season)

    yield workflow.build_default_subscription_workflow, payload, remote, calls, events
    sub_cache.SUB_CACHE.clear()


@pytest.mark.asyncio
async def test_concurrent_workflows_create_once_then_union_seasons(remote_workflow) -> None:
    import asyncio

    build, payload, remote, calls, events = remote_workflow
    results = await asyncio.gather(build().ensure_subscription(payload()), build().ensure_subscription(payload()))
    assert all(ok for ok, _ in results)
    assert [method for method, _ in calls].count("POST") == 1
    assert events.count("created") == 1
    remote[("movie", 42)] = {"uuid": "movie-42", "params": {"tmdb_id": 42, "media_type": "movie", "selected_seasons": []}}
    results = await asyncio.gather(build().ensure_subscription(payload(2)), build().ensure_subscription(payload(3)))
    assert all(ok for ok, _ in results)
    assert remote[("tv", 42)]["params"]["selected_seasons"] == [1, 2, 3]
    assert remote[("movie", 42)]["params"]["selected_seasons"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [400, 401, 403, 404, 405, 410, 422])
async def test_create_business_rejection_can_retry_after_configuration_fix(remote_workflow, monkeypatch, code) -> None:
    from forward_bridge import mediahelp_subscription_gateway as gateway

    build, payload, remote, calls, _ = remote_workflow

    async def reject(method, url, **kwargs):
        calls.append((method, kwargs.get("json")))
        return 200, {"code": code, "message": "configuration rejected"}, "", "configuration rejected"

    with monkeypatch.context() as rejected:
        rejected.setattr(gateway, "mh_request_json", reject)
        assert not (await build().ensure_subscription(payload()))[0]
    assert (await build().ensure_subscription(payload()))[0]
    assert [method for method, _ in calls] == ["POST", "POST"]
    assert ("tv", 42) in remote


@pytest.mark.asyncio
async def test_business_duplicate_without_visible_subscription_keeps_post_barrier(remote_workflow, monkeypatch) -> None:
    from forward_bridge import mediahelp_subscription_gateway as gateway

    build, payload, _, calls, _ = remote_workflow

    async def duplicate(method, url, **kwargs):
        calls.append((method, kwargs.get("json")))
        return 200, {"code": 400, "message": "已存在相同配置的订阅"}, "", "duplicate"

    monkeypatch.setattr(gateway, "mh_request_json", duplicate)
    assert not (await build().ensure_subscription(payload()))[0]
    assert not (await build().ensure_subscription(payload()))[0]
    assert [method for method, _ in calls] == ["POST"]


@pytest.mark.asyncio
@pytest.mark.parametrize("restart", [False, True])
async def test_failed_execute_retries_without_put_after_restart(remote_workflow, monkeypatch, restart) -> None:
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import sub_cache, subscription_receipts

    build, payload, remote, calls, events = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
    executed = []

    async def execute(uuid):
        executed.append(uuid)
        return len(executed) > 1, "executed" if len(executed) > 1 else "temporary execute failure"

    monkeypatch.setattr(gateway, "mh_execute_subscription", execute)
    assert not (await build().ensure_subscription(payload(2)))[0]
    if restart:
        sub_cache.SUB_CACHE.clear()
        monkeypatch.setattr(subscription_receipts.time, "time", lambda: 10**12)
    results = await asyncio.gather(build().ensure_subscription(payload(2)), build().ensure_subscription(payload(2)))
    assert all(ok for ok, _ in results)
    assert executed == ["tv-42", "tv-42"]
    assert [method for method, _ in calls] == ["PUT"]
    assert remote[("tv", 42)]["params"]["selected_seasons"] == [1, 2]
    assert events.count("updated_seasons") == 1


@pytest.mark.asyncio
async def test_cancelled_execute_remains_retryable_without_another_put(remote_workflow, monkeypatch) -> None:
    from forward_bridge import mediahelp_subscription_gateway as gateway

    build, payload, remote, calls, _ = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
    executed = []

    async def execute(uuid):
        executed.append(uuid)
        if len(executed) == 1:
            raise asyncio.CancelledError
        return True, "executed"

    monkeypatch.setattr(gateway, "mh_execute_subscription", execute)
    with pytest.raises(asyncio.CancelledError):
        await build().ensure_subscription(payload(2))
    assert (await build().ensure_subscription(payload(2)))[0]
    assert executed == ["tv-42", "tv-42"]
    assert [method for method, _ in calls] == ["PUT"]


@pytest.mark.asyncio
async def test_other_put_cannot_overwrite_pending_season_execution(remote_workflow, monkeypatch) -> None:
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge.sub_ops import mh_update_subscription_seasons

    build, payload, remote, calls, _ = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}

    async def fail_execute(uuid):
        return False, "temporary execute failure"

    with monkeypatch.context() as failed:
        failed.setattr(gateway, "mh_execute_subscription", fail_execute)
        assert not (await build().ensure_subscription(payload(2)))[0]
    result = await mh_update_subscription_seasons(42, [1, 2, 3], media_type="tv")
    assert not result[0] and "execution" in result[1]
    assert [method for method, _ in calls] == ["PUT"]
    assert (await build().ensure_subscription(payload(2)))[0]


def _resume_execute_process(root: str, remote: dict, queue) -> None:
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import sub_cache, subscription_coordination, subscription_receipts, subscription_workflow
    from forward_bridge.models import ForwardSubscribePayload
    from forward_bridge.subscription_events import SubscriptionEvents

    subscription_coordination.coordination_root = lambda: Path(root)
    subscription_receipts.coordination_root = lambda: Path(root)
    sub_cache.have_token = lambda: True
    subscription_workflow.get_enable_season_filter = lambda: True
    executed = []

    async def listing(*, strict=False):
        return list(remote.values())

    async def execute(uuid):
        executed.append(uuid)
        return True, "executed"

    async def unexpected_request(*args, **kwargs):
        raise AssertionError("restart must resume execute without POST or PUT")

    async def event(*args, **kwargs):
        pass

    sub_cache.mh_list_subscriptions = listing
    gateway.mh_execute_subscription = execute
    gateway.mh_request_json = unexpected_request
    SubscriptionEvents.emit_success = event
    SubscriptionEvents.emit_failure = event
    result = asyncio.run(
        subscription_workflow.build_default_subscription_workflow().ensure_subscription(
            ForwardSubscribePayload(tmdbid="42", name="Demo", type="tv", season=2),
        )
    )
    queue.put((result, executed))


@pytest.mark.asyncio
async def test_new_process_resumes_execution_after_put_confirmation_storage_failure(remote_workflow, monkeypatch, tmp_path) -> None:
    from forward_bridge import subscription_receipts as receipts
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable

    build, payload, remote, calls, _ = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
    write_state = receipts._write_state

    def fail_confirmation(kind, number, state):
        if state["state"] == "confirmed":
            raise SubscriptionStateUnavailable("state_unavailable: simulated receipt write failure")
        write_state(kind, number, state)

    with monkeypatch.context() as failed:
        failed.setattr(receipts, "_write_state", fail_confirmation)
        assert not (await build().ensure_subscription(payload(2)))[0]
    ctx = multiprocessing.get_context("spawn")
    queue = ctx.Queue()
    process = ctx.Process(target=_resume_execute_process, args=(str(tmp_path), remote, queue))
    process.start()
    try:
        result, executed = await asyncio.to_thread(queue.get, True, 20)
        assert result[0]
        assert executed == ["tv-42"]
    finally:
        await asyncio.to_thread(process.join, 10)
        if process.is_alive():
            process.terminate()
            process.join()
    assert process.exitcode == 0
    assert [method for method, _ in calls] == ["PUT"]
    assert not receipts.load_state("tv", 42).get("execute_pending")


@pytest.mark.asyncio
async def test_failed_preparation_allows_retry_before_any_post(remote_workflow, monkeypatch):
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge.subscription_receipts import load_state

    build, payload, _, calls, _ = remote_workflow

    async def unavailable():
        raise OSError("settings temporarily unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(gateway, "mh_get_defaults", unavailable)
        assert not (await build().ensure_subscription(payload()))[0]
    assert calls == []
    assert load_state("tv", 42) is None
    assert (await build().ensure_subscription(payload()))[0]


@pytest.mark.asyncio
async def test_mutation_checks_current_rules_only_at_send(remote_workflow):
    from forward_bridge.subscription_mutation import observe_subscription_mutations
    from forward_bridge.subscription_receipts import load_state

    build, payload, _, calls, _ = remote_workflow
    checks = []

    def reject(action, kind, tmdb_id):
        checks.append((action, kind, tmdb_id))
        return "reevaluate"

    with observe_subscription_mutations(reject) as first:
        assert await build().ensure_subscription(payload()) == (False, "reevaluate")
    assert first.denied_reason == "reevaluate" and first.submitted == 0
    assert load_state("tv", 42) is None
    with observe_subscription_mutations(lambda *_: None) as permitted:
        assert (await build().ensure_subscription(payload()))[0]
    assert permitted.submitted == 1
    with observe_subscription_mutations(reject) as existing:
        assert (await build().ensure_subscription(payload()))[0]
    assert existing.submitted == 0 and not existing.denied_reason
    with observe_subscription_mutations(reject) as update:
        assert await build().ensure_subscription(payload(2)) == (False, "reevaluate")
    assert update.submitted == 0 and update.denied_reason == "reevaluate"
    assert load_state("tv", 42) is None
    assert checks == [("create", "tv", 42), ("update_seasons", "tv", 42)]
    assert [method for method, _ in calls] == ["POST"]
    assert (await build().ensure_subscription(payload(2)))[0]


@pytest.mark.asyncio
async def test_uncertain_post_never_blindly_repeats(remote_workflow, monkeypatch) -> None:
    from forward_bridge import mediahelp_subscription_gateway as gateway

    build, payload, remote, calls, events = remote_workflow

    async def timeout(method, url, **kwargs):
        calls.append((method, kwargs.get("json")))
        raise TimeoutError("unknown side effect")

    monkeypatch.setattr(gateway, "mh_request_json", timeout)
    first = await build().ensure_subscription(payload())
    second = await build().ensure_subscription(payload())
    assert first[0] is False and second[0] is False
    assert "uncertain" in second[1]
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_typed_delete_retains_other_media_and_remaining_uuid(remote_workflow) -> None:
    from forward_bridge import sub_cache, sub_ops

    _build, _payload, remote, _calls, _events = remote_workflow
    remote[("movie", 42)] = {"uuid": "movie-42", "params": {"tmdb_id": 42, "media_type": "movie"}}
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
    remote[("tv-copy", 42)] = {"uuid": "tv-copy-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [2]}}
    ok, detail = await sub_ops.mh_delete_subscription(42, media_type="tv")
    assert ok, detail
    assert ("movie", 42) in remote
    assert ("tv-copy", 42) in remote
    assert sub_cache.get_sub_entry(42, "tv")["uuids"] == ["tv-copy-42"]


@pytest.mark.asyncio
async def test_concurrent_season_union_preserves_movie(remote_workflow) -> None:
    import asyncio

    build, payload, remote, calls, events = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1], "user_custom_links": ["old"]}}
    remote[("movie", 42)] = {"uuid": "movie-42", "params": {"tmdb_id": 42, "media_type": "movie", "selected_seasons": []}}
    results = await asyncio.gather(build().ensure_subscription(payload(2)), build().ensure_subscription(payload(3)))
    assert all(ok for ok, _ in results)
    assert remote[("tv", 42)]["params"]["selected_seasons"] == [1, 2, 3]
    assert remote[("tv", 42)]["params"]["user_custom_links"] == ["old"]
    assert remote[("movie", 42)]["params"]["selected_seasons"] == []


@pytest.mark.asyncio
async def test_share_put_and_season_update_share_fresh_params(remote_workflow, monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace

    from forward_bridge import sub_ops
    from tg_bot.features.share import share_mh

    build, payload, remote, calls, events = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1], "user_custom_links": ["old"]}}
    monkeypatch.setattr(share_mh, "mh_request_json", sub_ops.mh_request_json)
    monkeypatch.setattr(share_mh, "get_settings", lambda: SimpleNamespace(ENABLE_SEASON_FILTER=True, MEDIAHELP_BASE=""))

    async def execute(*args, **kwargs):
        return True, "ok"

    monkeypatch.setattr(share_mh, "mh_execute_subscription", execute)
    stale = {
        "uuid": "tv-42",
        "media_type": "tv",
        "selected_seasons": [1],
        "raw": {"params": {"media_type": "tv", "selected_seasons": [1], "user_custom_links": []}},
    }
    results = await asyncio.gather(
        build().ensure_subscription(payload(2)),
        share_mh._mh_update_subscription_and_add_link(42, "new-link", season=3, media_type="tv", entry=stale),
    )
    assert all(ok for ok, _ in results)
    assert remote[("tv", 42)]["params"]["selected_seasons"] == [1, 2, 3]
    assert remote[("tv", 42)]["params"]["user_custom_links"] == ["old", "new-link"]


def _read_update_barrier_process(root: str, rows: list[dict], queue) -> None:
    from forward_bridge import sub_cache, subscription_receipts
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable
    from forward_bridge.subscription_state_repo import SubscriptionStateRepo

    subscription_receipts.coordination_root = lambda: Path(root)
    sub_cache.have_token = lambda: True

    async def listing(*, strict=False):
        return rows

    sub_cache.mh_list_subscriptions = listing

    async def run():
        try:
            await SubscriptionStateRepo().refresh_entry(42, "tv")
        except SubscriptionStateUnavailable as exc:
            queue.put(str(exc))
        else:
            queue.put("unsafe: stale params accepted")

    asyncio.run(run())


@pytest.mark.asyncio
@pytest.mark.parametrize("season", [2, None])
async def test_share_receipt_confirmation_failure_blocks_stale_next_write(remote_workflow, monkeypatch, tmp_path, season) -> None:
    import copy
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from forward_bridge import sub_cache, sub_ops
    from forward_bridge import subscription_receipts as receipts
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable
    from tg_bot.features.share import share_mh

    build, payload, remote, calls, _ = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1], "user_custom_links": ["old"]}}
    stale = copy.deepcopy(list(remote.values()))

    async def lagged_list(*, strict=False):
        return copy.deepcopy(stale)

    write_state = receipts._write_state

    def fail_confirmation(kind, number, state):
        if state["state"] == "confirmed":
            raise SubscriptionStateUnavailable("state_unavailable: receipt write OSError")
        write_state(kind, number, state)

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", lagged_list)
    monkeypatch.setattr(share_mh, "mh_request_json", sub_ops.mh_request_json)
    monkeypatch.setattr(share_mh, "get_settings", lambda: SimpleNamespace(ENABLE_SEASON_FILTER=True, MEDIAHELP_BASE=""))
    execute = AsyncMock(return_value=(True, "ok"))
    monkeypatch.setattr(share_mh, "mh_execute_subscription", execute)
    with monkeypatch.context() as storage_failure:
        storage_failure.setattr(receipts, "_write_state", fail_confirmation)
        first = await share_mh._mh_update_subscription_and_add_link(42, "new-link", season=season, media_type="tv")
    assert first[0] is False and "state_unavailable" in first[1]
    execute.assert_not_awaited()
    state = receipts.load_state("tv", 42)
    assert state is not None and state["state"] == "updating"
    assert "params" not in state and "new-link" not in next(tmp_path.rglob("tv-42.json")).read_text()
    ctx = multiprocessing.get_context("spawn")
    queue = ctx.Queue()
    process = ctx.Process(target=_read_update_barrier_process, args=(str(tmp_path), stale, queue))
    process.start()
    try:
        assert "state_unavailable" in await asyncio.to_thread(queue.get, True, 15)
    finally:
        await asyncio.to_thread(process.join, 10)
        if process.is_alive():
            process.terminate()
            process.join()
    assert process.exitcode == 0
    next_request = await build().ensure_subscription(payload(3))
    assert next_request[0] is False and "state_unavailable" in next_request[1]
    assert [method for method, _ in calls] == ["PUT"]
    assert remote[("tv", 42)]["params"]["selected_seasons"] == ([1, 2] if season else [1])
    assert remote[("tv", 42)]["params"]["user_custom_links"] == ["old", "new-link"]
    stale[:] = copy.deepcopy(list(remote.values()))
    assert (await build().ensure_subscription(payload(3)))[0]
    assert remote[("tv", 42)]["params"]["selected_seasons"] == ([1, 2, 3] if season else [1, 3])
    assert remote[("tv", 42)]["params"]["user_custom_links"] == ["old", "new-link"]


@pytest.mark.asyncio
async def test_share_receipt_storage_failure_happens_before_put(remote_workflow, monkeypatch) -> None:
    from types import SimpleNamespace
    from unittest.mock import Mock

    from forward_bridge import sub_ops
    from forward_bridge import subscription_receipts as receipts
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable
    from tg_bot.features.share import share_mh

    _, _, remote, calls, _ = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
    monkeypatch.setattr(share_mh, "mh_request_json", sub_ops.mh_request_json)
    monkeypatch.setattr(share_mh, "get_settings", lambda: SimpleNamespace(ENABLE_SEASON_FILTER=True, MEDIAHELP_BASE=""))
    monkeypatch.setattr(receipts, "_write_state", Mock(side_effect=SubscriptionStateUnavailable("state_unavailable: receipt write OSError")))
    result = await share_mh._mh_update_subscription_and_add_link(42, "new-link", season=2, media_type="tv")
    assert result[0] is False and "state_unavailable" in result[1]
    assert calls == []


@pytest.mark.asyncio
async def test_share_confirmed_receipt_blocks_lagged_link_params(remote_workflow, monkeypatch) -> None:
    import copy
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from forward_bridge import sub_cache, sub_ops
    from tg_bot.features.share import share_mh

    build, payload, remote, calls, _ = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1], "user_custom_links": ["old"]}}
    stale = copy.deepcopy(list(remote.values()))

    async def lagged_list(*, strict=False):
        return copy.deepcopy(stale)

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", lagged_list)
    monkeypatch.setattr(share_mh, "mh_request_json", sub_ops.mh_request_json)
    monkeypatch.setattr(share_mh, "get_settings", lambda: SimpleNamespace(ENABLE_SEASON_FILTER=True, MEDIAHELP_BASE=""))
    monkeypatch.setattr(share_mh, "mh_execute_subscription", AsyncMock(return_value=(True, "ok")))
    assert (await share_mh._mh_update_subscription_and_add_link(42, "new-link", media_type="tv"))[0]
    result = await build().ensure_subscription(payload(3))
    assert result[0] is False and "complete remote params" in result[1]
    assert [method for method, _ in calls] == ["PUT"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 200])
async def test_share_definite_rejection_clears_barrier_for_retry(remote_workflow, monkeypatch, status) -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from forward_bridge import sub_ops
    from forward_bridge.subscription_receipts import load_state
    from tg_bot.features.share import share_mh

    _, _, remote, calls, _ = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}

    async def reject(method, url, **kwargs):
        calls.append((method, kwargs.get("json")))
        return status, {"code": 403}, "", "denied"

    monkeypatch.setattr(share_mh, "get_settings", lambda: SimpleNamespace(ENABLE_SEASON_FILTER=True, MEDIAHELP_BASE=""))
    execute = AsyncMock(return_value=(True, "ok"))
    monkeypatch.setattr(share_mh, "mh_execute_subscription", execute)
    with monkeypatch.context() as rejected:
        rejected.setattr(share_mh, "mh_request_json", reject)
        assert not (await share_mh._mh_update_subscription_and_add_link(42, "new-link", media_type="tv"))[0]
    execute.assert_not_awaited()
    assert load_state("tv", 42) is None
    monkeypatch.setattr(share_mh, "mh_request_json", sub_ops.mh_request_json)
    assert (await share_mh._mh_update_subscription_and_add_link(42, "new-link", media_type="tv"))[0]


@pytest.mark.asyncio
async def test_season_put_confirmation_failure_blocks_stale_next_write(remote_workflow, monkeypatch) -> None:
    import copy

    from forward_bridge import sub_cache
    from forward_bridge import subscription_receipts as receipts
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable

    build, payload, remote, calls, _ = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1], "user_custom_links": ["old"]}}
    stale = copy.deepcopy(list(remote.values()))

    async def lagged_list(*, strict=False):
        return copy.deepcopy(stale)

    write_state = receipts._write_state

    def fail_confirmation(kind, number, state):
        if state["state"] == "confirmed":
            raise SubscriptionStateUnavailable("state_unavailable: receipt write OSError")
        write_state(kind, number, state)

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", lagged_list)
    with monkeypatch.context() as storage_failure:
        storage_failure.setattr(receipts, "_write_state", fail_confirmation)
        first = await build().ensure_subscription(payload(2))
    assert first[0] is False
    second = await build().ensure_subscription(payload(3))
    assert second[0] is False and "state_unavailable" in second[1]
    assert [method for method, _ in calls] == ["PUT"]
    assert receipts.load_state("tv", 42)["state"] == "updating"
    stale[:] = copy.deepcopy(list(remote.values()))
    assert (await build().ensure_subscription(payload(3)))[0]
    assert remote[("tv", 42)]["params"]["selected_seasons"] == [1, 2, 3]


@pytest.mark.asyncio
async def test_season_put_receipt_storage_failure_happens_before_transport(remote_workflow, monkeypatch) -> None:
    from unittest.mock import Mock

    from forward_bridge import subscription_receipts as receipts
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable

    build, payload, remote, calls, _ = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
    with monkeypatch.context() as storage_failure:
        storage_failure.setattr(receipts, "_write_state", Mock(side_effect=SubscriptionStateUnavailable("state_unavailable: receipt write OSError")))
        assert not (await build().ensure_subscription(payload(2)))[0]
    assert calls == []
    assert (await build().ensure_subscription(payload(2)))[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 200])
async def test_season_put_definite_rejection_clears_barrier_for_retry(remote_workflow, monkeypatch, status) -> None:
    from forward_bridge import sub_ops
    from forward_bridge.subscription_receipts import load_state

    build, payload, remote, calls, _ = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}

    async def reject(method, url, **kwargs):
        calls.append((method, kwargs.get("json")))
        return status, {"code": 403}, "", "denied"

    with monkeypatch.context() as rejected:
        rejected.setattr(sub_ops, "mh_request_json", reject)
        assert not (await build().ensure_subscription(payload(2)))[0]
    assert load_state("tv", 42) is None
    assert (await build().ensure_subscription(payload(2)))[0]


@pytest.mark.asyncio
async def test_season_put_unknown_outcome_waits_for_remote_reconciliation(remote_workflow, monkeypatch) -> None:
    import copy

    import httpx

    from forward_bridge import sub_cache, sub_ops

    build, payload, remote, calls, _ = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
    stale = copy.deepcopy(list(remote.values()))
    request = sub_ops.mh_request_json

    async def lagged_list(*, strict=False):
        return copy.deepcopy(stale)

    async def timeout_after_write(method, url, **kwargs):
        await request(method, url, **kwargs)
        raise httpx.ReadTimeout("unknown update result")

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", lagged_list)
    with monkeypatch.context() as timeout:
        timeout.setattr(sub_ops, "mh_request_json", timeout_after_write)
        assert not (await build().ensure_subscription(payload(2)))[0]
    assert not (await build().ensure_subscription(payload(3)))[0]
    assert [method for method, _ in calls] == ["PUT"]
    stale[:] = copy.deepcopy(list(remote.values()))
    assert (await build().ensure_subscription(payload(3)))[0]
    assert remote[("tv", 42)]["params"]["selected_seasons"] == [1, 2, 3]


def test_pending_keys_include_media_type() -> None:
    from forward_bridge.state import ForwardState

    assert ForwardState.key(42, None, "movie") != ForwardState.key(42, None, "tv")


@pytest.mark.asyncio
async def test_menus_emit_typed_tokens_and_legacy_ambiguous_run_requires_reselection(monkeypatch) -> None:
    from forward_bridge import sub_cache
    from tg_bot.features.mediahelp import handlers

    sent, executed = [], []
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE.update(
        sub_cache._build_subscription_cache(
            [
                {"uuid": "movie-42", "params": {"tmdb_id": 42, "media_type": "movie", "name": "Movie"}},
                {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "name": "Show"}},
            ]
        )
    )

    async def refresh(*args, **kwargs):
        pass

    async def send(chat, text, **kwargs):
        sent.append((text, kwargs))

    async def execute(uuid):
        executed.append(uuid)
        return True, "ok"

    monkeypatch.setattr(handlers, "have_token", lambda: True)
    monkeypatch.setattr(handlers, "refresh_sub_cache", refresh)
    monkeypatch.setattr(handlers, "tg_send_message", send)
    monkeypatch.setattr(handlers, "mh_execute_subscription", execute)
    try:
        await handlers.send_run_menu(1, 1)
        callbacks = [button["callback_data"] for row in sent[-1][1]["reply_markup"]["inline_keyboard"] for button in row]
        assert any("run:m42" in data for data in callbacks)
        assert any("run:t42" in data for data in callbacks)
        assert all(len(data.encode("utf-8")) <= 64 for data in callbacks)
        await handlers.handle_cmd_run(1, ["42"])
        assert "重新选择" in sent[-1][0]
        assert executed == []
        await handlers.handle_cmd_run(1, ["t42"])
        assert executed == ["tv-42"]
    finally:
        sub_cache.SUB_CACHE.clear()


def _receipt_workflow_process(root: str, queue, start) -> None:
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import sub_cache, subscription_coordination, subscription_receipts, subscription_workflow
    from forward_bridge.models import ForwardSubscribePayload
    from forward_bridge.subscription_events import SubscriptionEvents

    directory = Path(root)
    subscription_coordination.coordination_root = lambda: directory
    subscription_receipts.coordination_root = lambda: directory
    sub_cache.have_token = lambda: True
    subscription_workflow.get_enable_season_filter = lambda: True
    events = []

    async def listing(*, strict=False):
        return []  # Remote visibility deliberately lags the confirmed POST.

    async def defaults():
        return {}

    async def meta(*args, **kwargs):
        return {"id": 42, "name": "Demo", "poster_path": "/poster.jpg"}

    async def post(method, url, **kwargs):
        assert method == "POST"
        with (directory / "posts").open("a") as stream:
            stream.write("POST\n")
        await asyncio.sleep(0.05)
        return 200, {"code": 0, "data": {"uuid": "shared-tv-uuid"}}, "", "created"

    async def event(self, kind, payload, **kwargs):
        events.append(kind)

    sub_cache.mh_list_subscriptions = listing
    gateway.mh_get_defaults = defaults
    gateway.mh_search_media_by_name = meta
    gateway.fetch_tmdb_by_id = meta
    gateway.mh_request_json = post
    SubscriptionEvents.emit_success = event
    SubscriptionEvents.emit_failure = event
    start.wait(15)
    result = asyncio.run(
        subscription_workflow.build_default_subscription_workflow().ensure_subscription(
            ForwardSubscribePayload(tmdbid="42", name="Demo", type="tv", season=1),
        )
    )
    queue.put((result, events))


@pytest.mark.asyncio
async def test_two_independent_processes_reuse_confirmed_receipt(tmp_path: Path) -> None:
    ctx = multiprocessing.get_context("spawn")
    queue, start = ctx.Queue(), ctx.Event()
    workers = [ctx.Process(target=_receipt_workflow_process, args=(str(tmp_path), queue, start)) for _ in range(2)]
    for process in workers:
        process.start()
    start.set()
    try:
        results = [await asyncio.to_thread(queue.get, True, 20) for _ in workers]
        assert all(result[0] for result, events in results)
        assert sum(events.count("created") for result, events in results) == 1
        assert (tmp_path / "posts").read_text().splitlines() == ["POST"]
    finally:
        for process in workers:
            await asyncio.to_thread(process.join, 10)
            if process.is_alive():
                process.terminate()
                process.join()
    assert all(process.exitcode == 0 for process in workers)


@pytest.mark.asyncio
async def test_missing_uuid_and_invisible_list_remain_uncertain(remote_workflow, monkeypatch) -> None:
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import subscription_receipts

    build, payload, remote, calls, events = remote_workflow

    async def no_uuid(method, url, **kwargs):
        calls.append((method, kwargs["json"]))
        return 200, {"code": 0}, "", "accepted"

    monkeypatch.setattr(gateway, "mh_request_json", no_uuid)
    first = await build().ensure_subscription(payload())
    assert first[0] is False
    assert subscription_receipts.load_state("tv", 42)["state"] == "uncertain"
    second = await build().ensure_subscription(payload())
    assert second[0] is False
    assert len(calls) == 1
    assert "created" not in events


@pytest.mark.asyncio
async def test_minimal_receipt_cannot_construct_put(remote_workflow, monkeypatch) -> None:
    from forward_bridge import sub_cache

    build, payload, remote, calls, events = remote_workflow
    assert (await build().ensure_subscription(payload()))[0]

    async def invisible(*, strict=False):
        return []

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", invisible)
    result = await build().ensure_subscription(payload(2))
    assert result[0] is False
    assert "complete remote params" in result[1]
    assert [method for method, _ in calls] == ["POST"]


@pytest.mark.asyncio
async def test_catalog_keeps_explicit_media_namespace(monkeypatch) -> None:
    from forward_bridge import catalog_resolver
    from forward_bridge.models import ForwardSubscribePayload

    calls = []

    async def fetch(tmdb_id, media_type):
        calls.append(media_type)
        return None if media_type == "movie" else {"name": "Unrelated TV"}

    monkeypatch.setattr(catalog_resolver, "fetch_tmdb_by_id", fetch)
    result = await catalog_resolver.CatalogResolver().enrich_payload(ForwardSubscribePayload(tmdbid="42", type="movie"))
    assert result.type == "movie"
    assert result.name == "TMDB:42"
    assert calls == ["movie"]


@pytest.mark.asyncio
async def test_guard_does_not_reclassify_business_os_error(tmp_path: Path) -> None:
    from forward_bridge.subscription_coordination import coordination_guard

    original = OSError("remote side effect unknown")
    with pytest.raises(OSError) as raised:
        async with coordination_guard("subscription", "tv-42", root=tmp_path):
            raise original
    assert raised.value is original


@pytest.mark.asyncio
async def test_failed_strict_refresh_never_posts(remote_workflow, monkeypatch) -> None:
    import httpx

    from forward_bridge import sub_cache

    build, payload, remote, calls, events = remote_workflow

    async def failed(*, strict=False):
        raise httpx.ReadTimeout("list timed out")

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", failed)
    result = await build().ensure_subscription(payload())
    assert result[0] is False
    assert "state_unavailable" in result[1]
    assert calls == []


@pytest.mark.asyncio
async def test_unknown_remote_identity_never_posts(remote_workflow) -> None:
    build, payload, remote, calls, events = remote_workflow
    remote[("", 42)] = {"uuid": "unknown-uuid", "params": {"tmdb_id": 42}}
    result = await build().ensure_subscription(payload())
    assert result[0] is False
    assert "identity_unavailable" in result[1]
    assert calls == []


@pytest.mark.asyncio
async def test_missing_remote_uuid_does_not_clear_durable_intent(remote_workflow) -> None:
    from forward_bridge import subscription_receipts

    build, payload, remote, calls, events = remote_workflow
    subscription_receipts.begin_create("tv", 42)
    remote[("tv", 42)] = {"params": {"tmdb_id": 42, "media_type": "tv"}}
    assert not (await build().ensure_subscription(payload()))[0]
    remote.clear()
    assert not (await build().ensure_subscription(payload()))[0]
    assert calls == []


def _apply_remote_request(method, url, kwargs, remote):
    import copy

    if method == "POST":
        body = kwargs["json"]
        key = body["media_type"], body["tmdb_id"]
        uuid = f"{key[0]}-{key[1]}"
        remote[key] = {"uuid": uuid, "params": copy.deepcopy(body)}
        return 200, {"code": 0, "data": {"uuid": uuid}}, "", "created"
    uuid = url.rsplit("/", 1)[-1]
    key = next(key for key, item in remote.items() if item["uuid"] == uuid)
    if method == "PUT":
        remote[key]["params"] = copy.deepcopy(kwargs["json"]["params"])
    elif method == "DELETE":
        del remote[key]
    return 200, {"code": 0}, "", "updated"


@pytest.mark.asyncio
async def test_share_empty_success_body_is_unconfirmed(remote_workflow, monkeypatch) -> None:
    from forward_bridge import sub_cache
    from tg_bot.features.share import share_mh

    build, payload, remote, calls, events = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1], "user_custom_links": []}}

    async def empty(*args, **kwargs):
        return 200, {}, "", ""

    monkeypatch.setattr(share_mh, "mh_request_json", empty)

    async def unexpected_execute(*args, **kwargs):
        pytest.fail("unconfirmed PUT must not execute")

    monkeypatch.setattr(share_mh, "mh_execute_subscription", unexpected_execute)
    result = await share_mh._mh_update_subscription_and_add_link(42, "new-link", media_type="tv")
    assert result[0] is False
    assert sub_cache.get_sub_entry(42, "tv")["raw"]["params"]["user_custom_links"] == []


@pytest.mark.asyncio
async def test_http_post_timeout_returns_uncertain_without_repeat(remote_workflow, monkeypatch) -> None:
    import httpx

    from forward_bridge import mediahelp_subscription_gateway as gateway

    build, payload, remote, calls, events = remote_workflow

    async def timeout(method, url, **kwargs):
        calls.append((method, kwargs.get("json")))
        raise httpx.ReadTimeout("POST response unknown")

    monkeypatch.setattr(gateway, "mh_request_json", timeout)
    first = await build().ensure_subscription(payload())
    second = await build().ensure_subscription(payload())
    assert first[0] is False and second[0] is False
    assert "state_unavailable" in first[1] and "uncertain" in second[1]
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_explicit_movie_keeps_namespace_despite_season(remote_workflow) -> None:
    build, payload, remote, calls, events = remote_workflow
    result = await build().ensure_subscription(payload(2, media_type="movie"))
    assert result[0] is True
    assert ("movie", 42) in remote
    assert ("tv", 42) not in remote
    assert calls[0][1]["selected_seasons"] == []


@pytest.mark.asyncio
async def test_gateway_legacy_update_resolves_unique_verified_identity(remote_workflow) -> None:
    from forward_bridge.mediahelp_subscription_gateway import MediaHelpSubscriptionGateway

    build, payload, remote, calls, events = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
    result = await MediaHelpSubscriptionGateway().update_seasons(42, [1, 2], ctx_notify={})
    assert result[0] is True
    assert remote[("tv", 42)]["params"]["selected_seasons"] == [1, 2]


@pytest.mark.asyncio
async def test_no_uuid_create_reconciles_actual_visible_seasons(remote_workflow, monkeypatch) -> None:
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import sub_cache

    build, payload, remote, calls, events = remote_workflow
    list_calls = 0

    async def delayed_listing(*, strict=False):
        nonlocal list_calls
        list_calls += 1
        return [] if list_calls == 1 else list(remote.values())

    async def accepted_without_uuid(method, url, **kwargs):
        calls.append((method, kwargs.get("json")))
        remote[("tv", 42)] = {"uuid": "existing-tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
        return 200, {"code": 0}, "", "accepted"

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", delayed_listing)
    monkeypatch.setattr(gateway, "mh_request_json", accepted_without_uuid)
    result = await build().ensure_subscription(payload(2))
    assert result[0] is True
    assert remote[("tv", 42)]["params"]["selected_seasons"] == [1, 2]
    assert events == ["updated_seasons"]
