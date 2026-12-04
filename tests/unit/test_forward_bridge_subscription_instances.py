from __future__ import annotations

import asyncio

import pytest

from tests.unit import test_forward_bridge_subscription_coordination as coordination_tests

remote_workflow = coordination_tests.remote_workflow


@pytest.mark.asyncio
async def test_confirmed_receipts_are_isolated_by_mediahelp_instance(remote_workflow, monkeypatch) -> None:
    from types import SimpleNamespace

    from forward_bridge import config, sub_cache

    build, payload, remote, calls, events = remote_workflow
    settings = SimpleNamespace(MEDIAHELP_BASE="https://mediahelp-a.invalid")
    monkeypatch.setattr(config, "_cur_settings", lambda: settings)
    assert (await build().ensure_subscription(payload(media_type="movie")))[0]
    instance_a = dict(remote)
    settings.MEDIAHELP_BASE = "https://mediahelp-b.invalid"
    remote.clear()
    sub_cache.SUB_CACHE.clear()
    assert (await build().ensure_subscription(payload(media_type="movie")))[0]
    assert [method for method, _ in calls] == ["POST", "POST"]
    assert ("movie", 42) in remote
    assert events == ["created", "created"]

    settings.MEDIAHELP_BASE = "https://mediahelp-a.invalid/"
    remote.clear()
    remote.update(instance_a)
    assert (await build().ensure_subscription(payload(media_type="movie")))[0]
    assert [method for method, _ in calls] == ["POST", "POST"]


@pytest.mark.asyncio
@pytest.mark.parametrize("season", [1, 2])
async def test_switch_during_strict_list_never_uses_old_instance_entry(remote_workflow, monkeypatch, season) -> None:
    from types import SimpleNamespace

    from forward_bridge import config, sub_cache

    build, payload, _, calls, events = remote_workflow
    settings = SimpleNamespace(MEDIAHELP_BASE="https://a.invalid")
    monkeypatch.setattr(config, "_cur_settings", lambda: settings)
    sent, release = asyncio.Event(), asyncio.Event()

    async def listing(*, strict=False):
        sent.set()
        await release.wait()
        return [{"uuid": "a-tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}]

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    operation = asyncio.create_task(build().ensure_subscription(payload(season)))
    await sent.wait()
    settings.MEDIAHELP_BASE = "https://b.invalid"
    release.set()
    result = await operation
    assert not result[0] and "instance" in result[1]
    assert calls == []
    assert not set(events).intersection({"already_subscribed", "updated_seasons", "created"})


@pytest.mark.asyncio
@pytest.mark.parametrize("response_code", [0, 400])
async def test_switch_after_post_preserves_origin_intent_and_other_instance_receipt(remote_workflow, monkeypatch, response_code) -> None:
    from types import SimpleNamespace

    from forward_bridge import config
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import subscription_receipts as receipts
    from forward_bridge.subscription_mutation import observe_subscription_mutations

    build, payload, _, calls, _ = remote_workflow
    settings = SimpleNamespace(MEDIAHELP_BASE="https://b.invalid")
    monkeypatch.setattr(config, "_cur_settings", lambda: settings)
    receipts.begin_create("tv", 42)
    settings.MEDIAHELP_BASE = "https://a.invalid"
    sent, release = asyncio.Event(), asyncio.Event()

    async def post(method, url, **kwargs):
        calls.append((method, url))
        sent.set()
        await release.wait()
        return 200, {"code": response_code, "message": "response", "data": {"uuid": "a-tv-42"}}, "", "response"

    monkeypatch.setattr(gateway, "mh_request_json", post)
    with observe_subscription_mutations(lambda *args: None) as observation:
        operation = asyncio.create_task(build().ensure_subscription(payload()))
        await sent.wait()
        settings.MEDIAHELP_BASE = "https://b.invalid"
        release.set()
        assert not (await operation)[0]
    assert calls == [("POST", "https://a.invalid/api/v1/subscription/create")]
    assert receipts.load_state("tv", 42)["state"] == "uncertain"
    settings.MEDIAHELP_BASE = "https://a.invalid"
    assert receipts.load_state("tv", 42)["state"] == "uncertain"
    from forward_bridge.mediahelp_instance import mediahelp_instance_key

    assert observation.instance_key == mediahelp_instance_key()


@pytest.mark.asyncio
async def test_concurrent_strict_reads_use_request_snapshots_instead_of_shared_cache(remote_workflow, monkeypatch) -> None:
    from forward_bridge import sub_cache
    from forward_bridge import subscription_state_repo as repo

    listings = iter(
        [
            [{"uuid": "a-tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}],
            [{"uuid": "b-tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [2]}}],
        ]
    )

    async def listing(*, strict=False):
        return next(listings)

    original = sub_cache.refresh_sub_cache_strict
    first_ready, second_done = asyncio.Event(), asyncio.Event()
    count = 0

    async def yield_after_refresh():
        nonlocal count
        count += 1
        first = count == 1
        snapshot = await original()
        if first:
            first_ready.set()
            await second_done.wait()
        else:
            second_done.set()
        return snapshot

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    monkeypatch.setattr(repo, "refresh_sub_cache_strict", yield_after_refresh)
    a = asyncio.create_task(repo.SubscriptionStateRepo().refresh_remote_entry(42, "tv"))
    await first_ready.wait()
    b = asyncio.create_task(repo.SubscriptionStateRepo().refresh_remote_entry(42, "tv"))
    results = await asyncio.gather(a, b)
    assert [entry["uuid"] for entry in results] == ["a-tv-42", "b-tv-42"]


@pytest.mark.asyncio
async def test_deleted_remote_subscription_does_not_resume_old_execute_receipt(remote_workflow, monkeypatch) -> None:
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import subscription_receipts as receipts

    build, payload, remote, calls, _ = remote_workflow
    remote[("tv", 42)] = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
    executed = []

    async def execute(uuid):
        executed.append(uuid)
        return len(executed) > 1, "temporary execute failure"

    monkeypatch.setattr(gateway, "mh_execute_subscription", execute)
    assert not (await build().ensure_subscription(payload(2)))[0]
    remote.clear()
    result = await build().ensure_subscription(payload(2))
    assert not result[0] and "reconciliation" in result[1]
    assert executed == ["tv-42"]
    assert [method for method, _ in calls] == ["PUT"]
    assert receipts.load_state("tv", 42)["execute_pending"]


@pytest.mark.asyncio
async def test_late_background_cache_refresh_cannot_overwrite_current_instance(remote_workflow, monkeypatch) -> None:
    from types import SimpleNamespace

    from forward_bridge import config, sub_cache
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable

    settings = SimpleNamespace(MEDIAHELP_BASE="https://a.invalid")
    monkeypatch.setattr(config, "_cur_settings", lambda: settings)
    sent, release = asyncio.Event(), asyncio.Event()

    async def listing(*, strict=False):
        sent.set()
        await release.wait()
        return [{"uuid": "a-tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}]

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    refresh = asyncio.create_task(sub_cache.refresh_sub_cache(force=True))
    await sent.wait()
    settings.MEDIAHELP_BASE = "https://b.invalid"
    release.set()
    with pytest.raises(SubscriptionStateUnavailable, match="instance"):
        await refresh
    assert sub_cache.get_sub_entry(42, "tv") is None


@pytest.mark.asyncio
async def test_cached_entry_from_old_instance_is_not_visible_to_state_repo(remote_workflow, monkeypatch) -> None:
    from types import SimpleNamespace

    from forward_bridge import config, sub_cache
    from forward_bridge.subscription_state_repo import SubscriptionStateRepo

    settings = SimpleNamespace(MEDIAHELP_BASE="https://a.invalid")
    monkeypatch.setattr(config, "_cur_settings", lambda: settings)
    sub_cache.confirm_sub_entry(42, "tv", {"uuid": "a-tv-42", "selected_seasons": [1]})
    settings.MEDIAHELP_BASE = "https://b.invalid"
    monkeypatch.setattr(sub_cache, "get_sub_cache_min_interval_sec", lambda: 0)
    assert await SubscriptionStateRepo().get_entry(42, "tv") is None


@pytest.mark.asyncio
async def test_instances_keep_separate_snapshots_when_a_list_returns_after_b_starts(remote_workflow, monkeypatch) -> None:
    from types import SimpleNamespace

    from forward_bridge import config, sub_cache
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable
    from forward_bridge.subscription_state_repo import SubscriptionStateRepo

    settings = SimpleNamespace(MEDIAHELP_BASE="https://a.invalid")
    monkeypatch.setattr(config, "_cur_settings", lambda: settings)
    sent, release = asyncio.Event(), asyncio.Event()
    count = 0

    async def listing(*, strict=False):
        nonlocal count
        count += 1
        if count == 1:
            sent.set()
            await release.wait()
            return [{"uuid": "a-tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}]
        return [{"uuid": "b-tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [2]}}]

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    a = asyncio.create_task(SubscriptionStateRepo().refresh_remote_entry(42, "tv"))
    await sent.wait()
    settings.MEDIAHELP_BASE = "https://b.invalid"
    b = asyncio.create_task(SubscriptionStateRepo().refresh_remote_entry(42, "tv"))
    release.set()
    results = await asyncio.gather(a, b, return_exceptions=True)
    assert isinstance(results[0], SubscriptionStateUnavailable)
    assert results[1]["uuid"] == "b-tv-42"
    assert sub_cache.get_sub_entry(42, "tv")["uuid"] == "b-tv-42"


def test_target_context_is_reentrant_and_receipt_cleanup_keeps_origin(monkeypatch, tmp_path) -> None:
    from types import SimpleNamespace

    from forward_bridge import config
    from forward_bridge import subscription_receipts as receipts
    from forward_bridge.mediahelp_instance import mediahelp_instance_key, mediahelp_target
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable

    monkeypatch.setattr(receipts, "coordination_root", lambda: tmp_path)
    settings = SimpleNamespace(MEDIAHELP_BASE="https://b.invalid")
    monkeypatch.setattr(config, "_cur_settings", lambda: settings)
    receipts.begin_create("tv", 42)
    settings.MEDIAHELP_BASE = "https://a.invalid"
    receipts.begin_create("tv", 42)
    expected = mediahelp_instance_key()
    with pytest.raises(SubscriptionStateUnavailable, match="instance changed"):
        with mediahelp_target(expected_instance_key=expected) as outer:
            with mediahelp_target() as inner:
                assert inner is outer
            settings.MEDIAHELP_BASE = "https://b.invalid"
            assert mediahelp_instance_key() == expected
            receipts.clear_state("tv", 42)
    assert receipts.load_state("tv", 42)["state"] == "uncertain"
    settings.MEDIAHELP_BASE = "https://a.invalid"
    assert receipts.load_state("tv", 42) is None
    with pytest.raises(SubscriptionStateUnavailable, match="expected target"):
        with mediahelp_target(expected_instance_key=mediahelp_instance_key("https://b.invalid")):
            pytest.fail("wrong expected instance accepted")


@pytest.mark.asyncio
async def test_direct_execute_cannot_report_success_after_instance_switch(monkeypatch) -> None:
    from types import SimpleNamespace

    import httpx

    from forward_bridge import config, endpoints

    settings = SimpleNamespace(MEDIAHELP_BASE="https://a.invalid")
    monkeypatch.setattr(config, "_cur_settings", lambda: settings)
    calls = []

    async def execute(method, url, **kwargs):
        calls.append((method, url))
        settings.MEDIAHELP_BASE = "https://b.invalid"
        return httpx.Response(200, json={"code": 0, "message": "executed"})

    monkeypatch.setattr(endpoints, "mh_request", execute)
    result = await endpoints.mh_execute_subscription("a-tv-42")
    assert not result[0] and "instance" in result[1]
    assert calls == [("POST", "https://a.invalid/api/v1/subscription/a-tv-42/execute")]


def test_relative_transport_url_cannot_follow_configuration_switch(monkeypatch) -> None:
    from types import SimpleNamespace

    from forward_bridge import auth_state, config
    from forward_bridge.mediahelp_instance import mediahelp_target
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable

    settings = SimpleNamespace(MEDIAHELP_BASE="https://a.invalid")
    monkeypatch.setattr(config, "_cur_settings", lambda: settings)
    with mediahelp_target():
        assert auth_state.mh_abs_url("/api/v1/subscription/list") == "https://a.invalid/api/v1/subscription/list"
        settings.MEDIAHELP_BASE = "https://b.invalid"
        try:
            with pytest.raises(SubscriptionStateUnavailable, match="instance"):
                auth_state.mh_abs_url("/api/v1/subscription/list")
        finally:
            settings.MEDIAHELP_BASE = "https://a.invalid"


@pytest.mark.asyncio
async def test_legacy_confirmed_receipt_cannot_authorize_new_instance(remote_workflow, tmp_path) -> None:
    import json
    import time

    build, payload, _, calls, _ = remote_workflow
    (tmp_path / "tv-42.json").write_text(
        json.dumps({"media_type": "tv", "tmdb_id": 42, "state": "confirmed", "uuid": "legacy-tv", "selected_seasons": [1], "time": time.time()}),
        encoding="utf-8",
    )
    assert (await build().ensure_subscription(payload()))[0]
    assert [method for method, _ in calls] == ["POST"]


@pytest.mark.asyncio
async def test_unscoped_legacy_intent_survives_other_instance_reconciliation(remote_workflow, monkeypatch, tmp_path) -> None:
    import json
    from types import SimpleNamespace

    from forward_bridge import config

    build, payload, remote, calls, _ = remote_workflow
    (tmp_path / "tv-42.json").write_text(json.dumps({"media_type": "tv", "tmdb_id": 42, "state": "uncertain", "time": 0}), encoding="utf-8")
    settings = SimpleNamespace(MEDIAHELP_BASE="https://b.invalid")
    monkeypatch.setattr(config, "_cur_settings", lambda: settings)
    remote[("tv", 42)] = {"uuid": "b-tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
    assert (await build().ensure_subscription(payload()))[0]
    remote.clear()
    settings.MEDIAHELP_BASE = "https://a.invalid"
    assert not (await build().ensure_subscription(payload()))[0]
    assert calls == []
