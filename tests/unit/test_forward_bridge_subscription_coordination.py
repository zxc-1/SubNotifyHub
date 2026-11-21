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
