import pytest

from application.usecases.subscription_entrypoints import library_actor, subscription_payload
from douban_hotlist.subscription_executor import reconcile_native
from tests.integration.media_workflows.test_native_entrypoints import native_env as _native_env
from tests.integration.media_workflows.test_native_entrypoints import prohibit_mediahelp as _prohibit_mediahelp
from tests.unit.test_hotlist_pending_reliability import KEY, pending
from tests.unit.test_hotlist_pending_reliability import env as _hotlist_env

native_env = _native_env  # noqa: F811
prohibit_mediahelp = _prohibit_mediahelp  # noqa: F811
hotlist_env = _hotlist_env  # noqa: F811


@pytest.fixture
def isolated_hotlist(hotlist_env, native_env, tmp_path, monkeypatch):
    # The native port settings must use the same per-test database as hotlist setup.
    monkeypatch.setattr(native_env[2], "TG_BOT_DB_PATH", str(tmp_path / "pending.db"), raising=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("default_available", [True, False])
async def test_native_hotlist_replays_persisted_permit_after_local_finish_failure(
    isolated_hotlist, native_env, prohibit_mediahelp, monkeypatch, default_available
):
    from domain.media_workflows.errors import MediaWorkflowError
    from domain.media_workflows.library import CloudEntry
    from douban_hotlist import backfill_flow, pending_flow, pending_store, store
    from douban_hotlist.backfill import backfill_next_page
    from douban_hotlist.resolver_subscription_ops import ensure_auto_subscription

    db, backend, _ = native_env
    monkeypatch.setattr("forward_bridge.subscription_mutation.observe_subscription_mutations", prohibit_mediahelp)
    monkeypatch.setattr("forward_bridge.subscription_api.ensure_mediahelp_subscription", prohibit_mediahelp)
    scope = {"chat_id": 1, "list_key": KEY}
    store.upsert_subscription(**scope, filters={"auto_rules": {}})
    generation = store.get_subscription(**scope)["generation"]

    async def metadata(*args, **kwargs):
        return type("Decision", (), {"status": "accept", "reasons": []})(), {}

    name = "Fixture TV"

    async def resolver(*args, **kwargs):
        return await ensure_auto_subscription(tmdb_id=32, media_type="tv", name=name, season=0)

    monkeypatch.setattr(pending_flow, "evaluate_item", metadata)
    monkeypatch.setattr(backfill_flow, "resolve_and_subscribe", resolver)
    complete = pending_store.finish_pending

    def fail_after_submission(*args, **kwargs):
        raise OSError("fixture final receipt unavailable")

    monkeypatch.setattr(pending_store, "finish_pending", fail_after_submission)
    interrupted = await backfill_next_page(**scope, count=1)
    assert not interrupted["ok"] and interrupted["reason"] == "STATE_WRITE_FAILED", interrupted
    permit = pending_store.reconciliation_permit(**scope, subject_id="42", generation=generation)
    assert permit["instance_key"] == backend.backend_instance_id
    assert permit["selected_seasons"] == [0]
    key = permit["command_key"]
    assert (await db.fetchone("SELECT request_key FROM mw_idempotency WHERE operation='subscription.ensure'"))[0] == key

    drive = backend._runtime.library_commands.drive
    drive.add(CloudEntry("b", "50", "0", "New default", True, 0, None, None, None))
    await backend.set_default_directory(library_actor("tg", "7"), "b", "50", 1, "new-default")
    if not default_available:

        async def unavailable_default():
            raise MediaWorkflowError("NOT_FOUND", "fixture default directory unavailable")

        monkeypatch.setattr(backend, "default_target", unavailable_default)
    name = "Updated Fixture Title"
    monkeypatch.setattr(pending_store, "finish_pending", complete)
    result = await backfill_next_page(**scope, count=1)
    assert result["ok"] and result["next_cursor"] == 1 and result["already"] == 1
    assert not pending()
    saved = await db.fetchall("SELECT title,target_root_id FROM mw_subscriptions")
    assert [tuple(row) for row in saved] == [("Fixture TV", "0")]
    assert len(await db.fetchall("SELECT 1 FROM mw_jobs WHERE kind='subscription.run'")) == 1
    assert len(await db.fetchall("SELECT 1 FROM mw_idempotency WHERE operation='subscription.ensure'")) == 1


async def _reconcile_tv(backend, season):
    payload = subscription_payload(42, "Fixture TV", "tv", season)
    payload["target"] = await backend.default_target()
    permit = {
        "command_key": "interrupted",
        "instance_key": backend.backend_instance_id,
        "tmdb_id": payload["tmdb_id"],
        "media_type": payload["media_type"],
        "selected_seasons": payload["selection"]["seasons"],
        "payload": payload,
    }
    return await reconcile_native(permit, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("selection", "season", "covered"),
    [
        pytest.param({"mode": "explicit", "seasons": [1, 2]}, 2, True, id="explicit-season"),
        pytest.param({"mode": "explicit", "seasons": [1, 2]}, 3, False, id="missing-season"),
        pytest.param({"mode": "explicit", "seasons": [1, 2]}, None, False, id="explicit-does-not-cover-all"),
        pytest.param({"mode": "all", "include_specials": True}, 0, True, id="specials-included"),
        pytest.param({"mode": "explicit", "seasons": [0], "episode_ranges": {"0": {"exclude_episodes": [3]}}}, 0, False, id="excluded-special"),
        pytest.param({"mode": "all", "episode_ranges": {"1": {"max_episode": 4}}}, 1, False, id="season-has-upper-bound"),
        pytest.param({"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"min_episode": 2}}}, 1, False, id="season-starts-late"),
        pytest.param({"mode": "all", "episode_ranges": {"2": {"min_episode": 3}}}, 1, True, id="unrelated-season-limit"),
        pytest.param({"mode": "all", "episode_ranges": {"2": {"min_episode": 1}, "3": {}}}, None, True, id="unrestricted-episodes"),
        pytest.param({"mode": "all", "episode_ranges": {"2": {"exclude_episodes": [1]}}}, None, False, id="all-seasons-have-to-be-covered"),
        pytest.param({"mode": "all", "include_specials": True, "episode_ranges": {"0": {"max_episode": 2}}}, None, True, id="all-regular-seasons"),
    ],
)
async def test_native_hotlist_reconciliation_requires_whole_requested_seasons(native_env, selection, season, covered):
    _, backend, _ = native_env
    actor = library_actor("hotlist", "1")
    payload = subscription_payload(42, "Fixture TV", "tv", None, run_immediately=False)
    await backend.ensure(actor, {**payload, "selection": selection}, "existing")
    expected = (True, "already_subscribed") if covered else (False, "create_budget_exhausted")
    assert await _reconcile_tv(backend, season) == expected


@pytest.mark.asyncio
async def test_native_hotlist_reconciliation_only_counts_active_subscriptions(native_env):
    db, backend, _ = native_env
    actor = library_actor("hotlist", "1")
    existing = await backend.ensure(actor, subscription_payload(42, "Fixture TV", "tv", 1, run_immediately=False), "existing")
    sub = existing["subscription"]
    assert await _reconcile_tv(backend, 1) == (True, "already_subscribed")
    paused = await backend.pause(actor, sub["subscription_id"], sub["revision"], "pause")
    assert await _reconcile_tv(backend, 1) == (False, "create_budget_exhausted")
    await backend.archive(actor, sub["subscription_id"], paused["revision"], "archive")
    assert await _reconcile_tv(backend, 1) == (False, "create_budget_exhausted")
    assert not await db.fetchall("SELECT 1 FROM mw_jobs WHERE kind='subscription.run'")


@pytest.mark.asyncio
async def test_native_hotlist_exhausted_specials_permit_stays_pending_until_s00_is_included(isolated_hotlist, native_env, prohibit_mediahelp, monkeypatch):
    from domain.media_workflows.errors import MediaWorkflowError
    from douban_hotlist import pending_flow, pending_store, store
    from douban_hotlist.models import HotlistItem
    from douban_hotlist.resolver_subscription_ops import ensure_auto_subscription

    db, backend, _ = native_env
    actor = library_actor("hotlist", "1")
    existing = await backend.ensure(actor, subscription_payload(42, "Fixture TV", "tv", None), "existing")
    scope = {"chat_id": 1, "list_key": KEY}
    store.upsert_subscription(**scope, filters={"auto_rules": {}})
    generation = store.get_subscription(**scope)["generation"]
    item = HotlistItem(subject_id="42", title="Fixture TV", year=2024, media_type="tv", rank=1, url="https://movie.douban.com/subject/42/")
    pending_store.put_pending(**scope, item=item, source="fixture", expected_generation=generation)
    opts = {**scope, "subject_id": item.subject_id, "generation": generation}
    seasons = iter([*range(1, 12), 0])
    ensure = backend.ensure

    async def lose_receipt(actor, payload, key):
        # The first 11 writes commit. The twelfth permit survives a failure before the native write.
        if payload["selection"]["seasons"] != [0]:
            await ensure(actor, payload, key)
        raise MediaWorkflowError("MEDIA_RUNTIME_UNAVAILABLE", "fixture interrupted")

    async def resolver(*args, **kwargs):
        return await ensure_auto_subscription(tmdb_id=42, media_type="tv", name=item.title, season=next(seasons))

    monkeypatch.setattr(backend, "ensure", lose_receipt)
    for _ in range(12):
        result = await pending_flow.consume_pending(**opts, resolver=resolver)
        assert result == {"category": "created_fail", "reason": "native_failed:MEDIA_RUNTIME_UNAVAILABLE"}

    assert pending_store.creation_budget_exhausted(**opts)
    permit = pending_store.reconciliation_permit(**opts)
    assert permit["selected_seasons"] == [0]
    assert not await db.fetchone("SELECT 1 FROM mw_idempotency WHERE request_key=?", (permit["command_key"],))
    ensure_count = "SELECT count(*) FROM mw_idempotency WHERE operation='subscription.ensure'"
    assert (await db.fetchone(ensure_count))[0] == 12

    monkeypatch.setattr(backend, "ensure", prohibit_mediahelp)
    result = await pending_flow.consume_pending(**opts, resolver=prohibit_mediahelp)
    assert result == {"category": "metadata_pending", "reason": "create_budget_exhausted"}
    retained = pending()[item.subject_id]
    assert retained["create_attempts"] == 12
    assert retained["next_retry_ts"] is not None

    sub = existing["subscription"]
    await backend.update_selection(actor, sub["subscription_id"], sub["revision"], {"mode": "all", "include_specials": True}, "enable-specials")
    result = await pending_flow.consume_pending(**opts, resolver=prohibit_mediahelp)
    assert result == {"category": "already_subscribed", "reason": "already_subscribed"}
    assert item.subject_id not in pending()
    assert (await db.fetchone(ensure_count))[0] == 12
    assert (await db.fetchone("SELECT count(*) FROM mw_jobs WHERE kind='subscription.run'"))[0] == 1
