"""真实 SQLite 下，资料待办独立于排名、分页和抓榜可用性。"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from douban_hotlist import backfill_flow, poll_auto_create, poll_fetch, resolver, store
from douban_hotlist.models import HotlistItem
from douban_hotlist.poller_flow import run_process_one_list
from douban_hotlist.utils import canonical_list_url
from settings.runtime import reload_settings, set_settings
from tg_bot.storage import db, schema

KEY = "movie_real_time_hotest"


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TG_BOT_DB_PATH", str(tmp_path / "pending.db"))
    monkeypatch.setenv("SUBNOTIFYHUB_DATA_DIR", str(tmp_path / "data"))
    set_settings(None)
    reload_settings()
    db.close_db()
    db._DB_INITIALIZED = False
    db._DB_INITIALIZED_FOR = ""
    schema.init_db()
    state: dict[str, Any] = {"items": ["42"], "year": None, "created": [], "failure": False, "now": 1000.0}

    async def fetch(**kwargs):
        if state["failure"]:
            raise RuntimeError("offline")
        start, count = kwargs.get("start", 0), kwargs.get("count", 20)
        return (
            200,
            {
                "subject_collection": {"name": "实时热门电影"},
                "subject_collection_items": [
                    {"id": sid, "title": "电影" + sid, "url": f"https://movie.douban.com/subject/{sid}/", **state.get("api_fields", {})}
                    for sid in state["items"][start : start + count]
                ],
            },
            "",
        )

    async def meta(_sid, **_kwargs):
        return {"year": state["year"], "media_type_hint": "movie", "tags": []}

    async def unavailable_html(*_args, **_kwargs):
        raise RuntimeError("offline HTML boundary")

    async def subscribe(sid, **_kwargs):
        from forward_bridge.subscription_mutation import before_subscription_mutation

        before_subscription_mutation("create", "movie", int(sid))
        state["created"].append(sid)
        return True, "ok"

    async def send(*_args, **_kwargs):
        pass

    monkeypatch.setattr(backfill_flow, "fetch_hotlist_api_page", fetch)
    monkeypatch.setattr(poll_fetch, "fetch_collection_items", fetch)
    monkeypatch.setattr(poll_fetch, "fetch_text", unavailable_html)
    monkeypatch.setattr(resolver, "resolve_subject_meta", meta)
    monkeypatch.setattr(backfill_flow, "resolve_subject_meta", meta)
    monkeypatch.setattr(backfill_flow, "resolve_and_subscribe", subscribe)
    monkeypatch.setattr(poll_auto_create, "resolve_and_subscribe", subscribe)
    monkeypatch.setattr(backfill_flow, "tg_send_message", send)
    yield state
    db.close_db()
    db._DB_INITIALIZED = False
    db._DB_INITIALIZED_FOR = ""


def sub(filters=None, chat_id=1):
    store.upsert_subscription(chat_id=chat_id, list_key=KEY, filters=filters or {"auto_rules": {"year_min": 2020}})


def filters(chat_id=1):
    return (store.get_subscription(chat_id=chat_id, list_key=KEY) or {}).get("filters") or {}


def pending(chat_id=1):
    return (filters(chat_id).get("_hotlist_state") or {}).get("pending") or {}


async def poll():
    await run_process_one_list(list_key=KEY, list_url=canonical_list_url(KEY))


@pytest.mark.asyncio
async def test_completed_page_reports_notification_failure_separately(env, monkeypatch):
    sub({"auto_rules": {}})

    async def unavailable(*args, **kwargs):
        raise OSError("Telegram unavailable")

    monkeypatch.setattr(backfill_flow, "tg_send_message", unavailable)
    result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert result["ok"] and result["created_ok"] == 1
    assert result["notification_failed"] is True
    assert filters()["backfill_cursor"] == result["next_cursor"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [False, True])
async def test_backfill_pending_retries_after_dropoff_or_full_fetch_failure(env, monkeypatch, failure):
    sub()
    result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert "42" in pending(), "严格资料缺失必须在推进 seen/游标前持久化"
    assert result["metadata_pending"] == 1
    assert result["skipped"] == 0
    assert pending()["42"]["create_attempts"] == 0
    from douban_hotlist import pending_store

    monkeypatch.setattr(pending_store, "_now", lambda: 10**12)
    env.update(items=[], year=2024, failure=failure)
    await poll()
    assert env["created"] == ["42"]
    assert pending() == {}
    status = filters()["_hotlist_state"]["status"]
    assert status["created_ok"] == 1
    assert status["last_subscription_success"]


@pytest.mark.asyncio
async def test_backfill_resolver_runtime_error_keeps_retry_without_create_budget(env):
    sub({"auto_rules": {}})

    async def boom(*_args, **_kwargs):
        raise RuntimeError("resolver interrupted")

    from unittest.mock import patch

    with patch.object(backfill_flow, "resolve_and_subscribe", boom):
        result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert result["metadata_pending"] == 1
    assert result["created_fail"] == 0
    assert pending()["42"]["create_attempts"] == 0


@pytest.mark.asyncio
async def test_pending_write_failure_does_not_advance_seen_or_cursor(env, monkeypatch):
    sub()
    from douban_hotlist import store_subscription_ops

    def fail(*_args, **_kwargs):
        raise sqlite3.OperationalError("commit unavailable")

    monkeypatch.setattr(store_subscription_ops, "_save_filters", fail)
    result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert result["ok"] is False
    assert result["reason"] == "STATE_WRITE_FAILED"
    assert store.get_seen_in(chat_id=1, list_key=KEY, subject_ids=["42"]) == set()
    assert filters().get("backfill_cursor", 0) == 0


@pytest.mark.asyncio
async def test_cancelled_backfill_propagates_after_waiting_for_workers(env, monkeypatch):
    sub({"auto_rules": {}})

    async def cancel(*_args, **_kwargs):
        raise asyncio.CancelledError

    monkeypatch.setattr(backfill_flow, "resolve_and_subscribe", cancel)
    with pytest.raises(asyncio.CancelledError):
        await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert filters().get("backfill_cursor", 0) == 0


@pytest.mark.asyncio
async def test_pending_paused_retry_stays_visible_then_resumes(env, monkeypatch):
    sub()
    await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert "42" in pending()
    from douban_hotlist import pending_store

    monkeypatch.setattr(pending_store, "_now", lambda: 10**12)
    store.patch_subscription_filters(chat_id=1, list_key=KEY, patch={"notify_new_items": False})
    env.update(items=[], year=2024)
    await poll()
    assert env["created"] == []
    assert pending()["42"]["reason"] == "paused"
    store.patch_subscription_filters(chat_id=1, list_key=KEY, patch={"notify_new_items": True})
    await poll()
    assert env["created"] == ["42"]


def test_pending_atomic_items_survive_rule_patch_and_capacity_fails_closed(env):
    sub()
    from douban_hotlist.pending_store import PendingCapacityError, put_pending

    for sid in ("42", "43"):
        put_pending(chat_id=1, list_key=KEY, item=HotlistItem(sid, sid, "", rank=1), source="poll")
    store.patch_subscription_filters(chat_id=1, list_key=KEY, patch={"auto_rules": {"year_min": 2021}})
    assert set(pending()) == {"42", "43"}
    with pytest.raises(PendingCapacityError):
        put_pending(chat_id=1, list_key=KEY, item=HotlistItem("44", "44", ""), source="poll", capacity=2)
    assert set(pending()) == {"42", "43"}


@pytest.mark.asyncio
async def test_rules_changed_during_resolver_are_reevaluated_before_submit(env, monkeypatch):
    sub({"auto_rules": {"year_min": 2020}})
    env["year"] = 2024

    async def changed(sid, **_kwargs):
        from forward_bridge.subscription_mutation import before_subscription_mutation

        store.patch_subscription_filters(chat_id=1, list_key=KEY, patch={"auto_rules": {"year_min": 2030}})
        before_subscription_mutation("create", "movie", int(sid))
        env["created"].append(sid)
        return True, "ok"

    monkeypatch.setattr(backfill_flow, "resolve_and_subscribe", changed)
    result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert env["created"] == []
    assert result["rule_rejected"] == 1
    assert pending() == {}
    assert store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"]) == {}


@pytest.mark.asyncio
async def test_deleted_recreated_subscription_is_not_mutated_by_old_worker(env, monkeypatch):
    sub({"auto_rules": {}})
    old_generation = store.get_subscription(chat_id=1, list_key=KEY)["generation"]

    async def recreated(sid, **_kwargs):
        from forward_bridge.subscription_mutation import before_subscription_mutation

        store.delete_subscription(chat_id=1, list_key=KEY)
        sub({"auto_rules": {"year_min": 2030}})
        before_subscription_mutation("create", "movie", int(sid))
        env["created"].append(sid)
        return True, "ok"

    monkeypatch.setattr(backfill_flow, "resolve_and_subscribe", recreated)
    result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert result["ok"] is False
    assert store.get_subscription(chat_id=1, list_key=KEY)["generation"] != old_generation
    assert env["created"] == []
    assert filters()["auto_rules"] == {"year_min": 2030}
    assert filters().get("backfill_cursor", 0) == 0


@pytest.mark.asyncio
async def test_concurrent_backfill_requests_advance_one_page(env, monkeypatch):
    sub({"auto_rules": {}})
    entered, release = asyncio.Event(), asyncio.Event()
    original = backfill_flow.resolve_and_subscribe

    async def slow(*args, **kwargs):
        entered.set()
        await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(backfill_flow, "resolve_and_subscribe", slow)
    first = asyncio.create_task(backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY))
    await entered.wait()
    second = asyncio.create_task(backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY))
    await asyncio.sleep(0)
    release.set()
    results = await asyncio.gather(first, second)
    assert env["created"] == ["42"]
    assert sum(bool(result.get("already_processed")) for result in results) == 1
    assert filters()["backfill_cursor"] == 20


@pytest.mark.asyncio
async def test_new_user_unseen_respects_shared_success_without_metadata(env, monkeypatch):
    sub({"auto_rules": {}})
    await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert env["created"] == ["42"]
    sub({"auto_rules": {"year_min": 2020}}, chat_id=2)

    async def no_metadata(*_args, **_kwargs):
        raise AssertionError("成功去重必须先于任何资料读取")

    monkeypatch.setattr(resolver, "resolve_subject_meta", no_metadata)
    await poll()
    assert env["created"] == ["42"]
    assert filters(2)["_hotlist_state"]["status"]["already_subscribed"] == 1
    assert pending(2) == {}


@pytest.mark.asyncio
async def test_all_201_ignores_are_respected(env):
    sub({"auto_rules": {}})
    for number in range(201):
        store.add_ignore(chat_id=1, list_key=KEY, subject_id=str(number + 1))
    env["items"] = ["1", "201"]
    result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert env["created"] == []
    assert result["candidates"] == 0


@pytest.mark.asyncio
async def test_top50_new_only_baseline_and_extension_do_not_create_history(env):
    sub({"sub_policy": "new_only", "page_size": 20, "auto_rules": {"auto_top_n": 50}})
    store.patch_subscription_system_filters(chat_id=1, list_key=KEY, patch={"baseline_ready": False})
    env["items"] = [str(number) for number in range(1, 51)]
    await backfill_flow.run_init_baseline_after_subscribe(chat_id=1, list_key=KEY)
    assert filters()["baseline_coverage"] == 50
    assert len(store.get_seen_in(chat_id=1, list_key=KEY, subject_ids=env["items"])) == 50
    await poll()
    assert env["created"] == []


@pytest.mark.asyncio
async def test_scan_extension_seeds_current_extra_items_before_new_detection(env):
    sub({"sub_policy": "new_only", "page_size": 20, "auto_rules": {"auto_top_n": 20}})
    store.patch_subscription_system_filters(chat_id=1, list_key=KEY, patch={"baseline_ready": False})
    env["items"] = [str(number) for number in range(1, 51)]
    await poll()
    store.patch_subscription_filters(chat_id=1, list_key=KEY, patch={"auto_rules": {"auto_top_n": 50}})
    await poll()
    assert filters()["baseline_coverage"] == 50
    assert env["created"] == []
    env["items"] = ["99"] + env["items"]
    await poll()
    assert env["created"] == ["99"]


def test_auto_state_success_is_monotonic_and_write_failures_propagate(env, monkeypatch):
    store.upsert_auto_state(list_key=KEY, subject_id="42", prefer_media_type="movie", ok=True)
    store.upsert_auto_state(list_key=KEY, subject_id="42", prefer_media_type="movie", ok=False, reason="timeout")
    assert store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"])["42::movie"]["last_ok"] is True
    from douban_hotlist import store_seen_auto_ops

    def failed(*_args, **_kwargs):
        raise sqlite3.OperationalError("cannot write")

    monkeypatch.setattr(store_seen_auto_ops._db, "_with_retry", failed)
    with pytest.raises(sqlite3.OperationalError):
        store.upsert_auto_state(list_key=KEY, subject_id="43", ok=True)


@pytest.mark.asyncio
async def test_submitted_uncertain_counts_once_and_creation_budget_is_preserved(env, monkeypatch):
    sub({"auto_rules": {}})

    async def uncertain(sid, **_kwargs):
        from forward_bridge.subscription_mutation import before_subscription_mutation

        before_subscription_mutation("create", "movie", int(sid))
        return False, "uncertain"

    monkeypatch.setattr(backfill_flow, "resolve_and_subscribe", uncertain)
    for _ in range(12):
        result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY, explicit_start=0)
        assert result["created_fail"] == 1
    assert pending()["42"]["create_attempts"] == 12
    store.patch_subscription_filters(chat_id=1, list_key=KEY, patch={"auto_rules": {"year_min": 2020}})
    result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY, explicit_start=0)
    assert result["created_fail"] == 0
    assert pending()["42"]["reason"] == "create_budget_exhausted"
    assert store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"])["42::movie"]["attempt_count"] == 12


@pytest.mark.asyncio
async def test_partial_baseline_does_not_become_ready_from_any_seen(env, monkeypatch):
    sub({"sub_policy": "new_only", "page_size": 20, "auto_rules": {"auto_top_n": 50}})
    store.patch_subscription_system_filters(chat_id=1, list_key=KEY, patch={"baseline_ready": False})
    env["items"] = [str(number) for number in range(1, 51)]
    original = backfill_flow.fetch_hotlist_api_page

    async def partial(**kwargs):
        if kwargs.get("start", 0) >= 20:
            raise RuntimeError("second page unavailable")
        return await original(**kwargs)

    monkeypatch.setattr(backfill_flow, "fetch_hotlist_api_page", partial)
    await backfill_flow.run_init_baseline_after_subscribe(chat_id=1, list_key=KEY)
    assert filters()["baseline_ready"] is False
    from douban_hotlist.poll_prepare import build_subscriber_config

    assert build_subscriber_config(KEY, store.get_subscription(chat_id=1, list_key=KEY)).baseline_ready is False
    assert len(store.get_seen_in(chat_id=1, list_key=KEY, subject_ids=env["items"])) == 20


@pytest.mark.asyncio
async def test_baseline_zero_insert_is_verified_against_full_target_set(env):
    sub({"auto_rules": {}})
    store.patch_subscription_system_filters(chat_id=1, list_key=KEY, patch={"baseline_ready": False})
    store.add_seen_many(chat_id=1, list_key=KEY, subject_ids=["42"], source="baseline")
    await backfill_flow.run_init_baseline_after_subscribe(chat_id=1, list_key=KEY)
    assert filters()["baseline_ready"] is True


@pytest.mark.asyncio
async def test_baseline_silent_seen_write_failure_never_marks_ready(env):
    sub({"auto_rules": {}})
    store.patch_subscription_system_filters(chat_id=1, list_key=KEY, patch={"baseline_ready": False})
    db._with_retry(lambda conn: conn.execute("CREATE TRIGGER fail_seen BEFORE INSERT ON douban_hotlist_seen BEGIN SELECT RAISE(IGNORE); END"))
    from douban_hotlist.baseline_state import SeenWriteError

    with pytest.raises(SeenWriteError):
        await backfill_flow.run_init_baseline_after_subscribe(chat_id=1, list_key=KEY)
    assert filters()["baseline_ready"] is False


@pytest.mark.asyncio
async def test_old_empty_preference_success_does_not_prove_strong_target(env):
    sub({"auto_rules": {"media": "movie"}})
    env["year"] = 2024
    store.upsert_auto_state(list_key=KEY, subject_id="42", prefer_media_type="", ok=True)
    result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert result["created_ok"] == 1
    assert env["created"] == ["42"]


@pytest.mark.asyncio
async def test_legacy_auto_executor_uses_durable_per_subscriber_pending(env):
    sub()
    from douban_hotlist.flow_types import HotlistPollContext, HotlistPollState
    from douban_hotlist.poll_prepare import build_subscriber_config

    item = HotlistItem("42", "电影42", "", rank=1)
    cfg = build_subscriber_config(KEY, store.get_subscription(chat_id=1, list_key=KEY))
    ctx = HotlistPollContext(list_key=KEY, list_url=canonical_list_url(KEY), subscribers=[cfg])
    state = HotlistPollState(per_chat={1: {"cfg": cfg, "unseen_items": [item]}}, subj_hints={"42::movie": {"title": item.title}})
    await poll_auto_create.execute_one_auto_subscription("42::movie", ctx=ctx, state=state)
    assert env["created"] == []
    assert pending()["42"]["metadata_attempts"] == 1
    assert pending()["42"]["create_attempts"] == 0
    assert store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"]) == {}


@pytest.mark.asyncio
async def test_legacy_batch_executor_propagates_worker_cancellation(env):
    from types import SimpleNamespace

    from douban_hotlist.flow_types import HotlistPollContext, HotlistPollState

    async def cancel(_key):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await poll_auto_create.execute_auto_subscriptions(
            HotlistPollContext(list_key=KEY, list_url=""),
            HotlistPollState(auto_need_keys={"42::movie"}),
            settings=SimpleNamespace(),
            executor=cancel,
            on_complete=lambda: None,
        )


@pytest.mark.asyncio
async def test_poll_retry_is_counted_once_when_item_remains_on_current_list(env, monkeypatch):
    sub()
    await poll()
    assert "42" in pending()
    from douban_hotlist import pending_store

    monkeypatch.setattr(pending_store, "_now", lambda: 10**12)
    env["year"] = 2024
    await poll()
    status = filters()["_hotlist_state"]["status"]
    assert status["created_ok"] == 1
    assert status["already_subscribed"] == 0


@pytest.mark.asyncio
async def test_rule_rejection_preserves_public_reason_after_removing_pending(env):
    sub()
    env["year"] = 2012
    result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert result["rule_rejected"] == 1
    assert pending() == {}
    assert "year_min" in filters()["_hotlist_state"]["status"]["reason"]


@pytest.mark.asyncio
async def test_external_success_local_commit_failure_keeps_pending_and_is_deduped(env, monkeypatch):
    sub({"auto_rules": {}})
    from douban_hotlist import pending_store, store_subscription_ops

    original = store_subscription_ops._save_filters
    failed = False

    def fail_final(conn, **kwargs):
        nonlocal failed
        state = kwargs["filters"].get("_hotlist_state") or {}
        success = conn.execute(
            "SELECT last_ok FROM douban_hotlist_auto_state_v2 WHERE list_key=? AND subject_id=? AND prefer_media_type='movie'", (KEY, "42")
        ).fetchone()
        if not failed and "42" not in (state.get("pending") or {}) and success and success[0]:
            failed = True
            raise sqlite3.OperationalError("receipt write failed")
        return original(conn, **kwargs)

    monkeypatch.setattr(store_subscription_ops, "_save_filters", fail_final)
    first = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert first["ok"] is False
    assert first["reason"] == "STATE_WRITE_FAILED"
    assert pending()["42"]["create_attempts"] == 1
    assert pending()["42"]["reason"] == "state_write_failed"
    assert filters()["_hotlist_state"]["status"]["metadata_pending"] == 1
    assert filters().get("backfill_cursor", 0) == 0

    async def remote_existing(_sid, **_kwargs):
        return True, "already"

    monkeypatch.setattr(poll_auto_create, "resolve_and_subscribe", remote_existing)
    monkeypatch.setattr(pending_store, "_now", lambda: 10**12)
    env["items"] = []
    await poll()
    assert env["created"] == ["42"]
    assert pending() == {}
    assert store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"])["42::movie"]["attempt_count"] == 1


@pytest.mark.asyncio
async def test_permit_commit_failure_is_explicit_and_does_not_consume_budget(env, monkeypatch):
    sub({"auto_rules": {}})
    from douban_hotlist import store_subscription_ops

    original = store_subscription_ops._save_filters

    def fail_permit(conn, **kwargs):
        rows = (kwargs["filters"].get("_hotlist_state") or {}).get("pending") or {}
        if (rows.get("42") or {}).get("permit"):
            raise sqlite3.OperationalError("permit commit failed")
        return original(conn, **kwargs)

    monkeypatch.setattr(store_subscription_ops, "_save_filters", fail_permit)
    result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert result["ok"] is False
    assert result["reason"] == "STATE_WRITE_FAILED"
    assert env["created"] == []
    assert pending()["42"]["create_attempts"] == 0
    assert store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"]) == {}
    assert store.get_seen_in(chat_id=1, list_key=KEY, subject_ids=["42"]) == set()


def test_concurrent_pending_inserts_and_rule_save_preserve_all_items(env):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from douban_hotlist.pending_store import put_pending

    sub()
    barrier = Barrier(3)

    def insert_range(first):
        barrier.wait()
        for number in range(first, first + 10):
            put_pending(chat_id=1, list_key=KEY, item=HotlistItem(str(number), str(number), ""), source="poll")

    def save_rules():
        barrier.wait()
        store.patch_subscription_filters(chat_id=1, list_key=KEY, patch={"auto_rules": {"year_min": 2025}})

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(insert_range, 1), pool.submit(insert_range, 11), pool.submit(save_rules)]
        for future in futures:
            future.result()
    assert set(pending()) == {str(number) for number in range(1, 21)}
    assert filters()["auto_rules"] == {"year_min": 2025}


@pytest.mark.asyncio
async def test_restart_recovers_pending_and_rechecks_saved_admission_rank(env):
    sub({"page_size": 20, "auto_rules": {"auto_top_n": 50, "year_min": 2020}})
    store.patch_subscription_system_filters(chat_id=1, list_key=KEY, patch={"backfill_cursor": 40})
    env["items"] = [str(number) for number in range(1, 42)]
    await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert pending()["41"]["admitted_rank"] == 41
    db.close_db()
    db._DB_INITIALIZED = False
    db._DB_INITIALIZED_FOR = ""
    schema.init_db()
    env["items"] = [str(number) for number in range(1, 40)] + ["41"]
    env["year"] = 2024
    store.patch_subscription_filters(chat_id=1, list_key=KEY, patch={"auto_rules": {"auto_top_n": 40, "year_min": 2020}})
    await poll()
    assert "41" not in env["created"], "规则改成 Top40 后按历史入选41重评，不能借当前前移绕过"
    assert "41" not in pending()


@pytest.mark.asyncio
@pytest.mark.parametrize("total", [0, 25, 45])
async def test_poll_initial_baseline_covers_explicit_pages_without_refetching_first_page(env, monkeypatch, total):
    sub({"page_size": 20, "baseline_pages": 2, "auto_rules": {}})
    store.patch_subscription_system_filters(chat_id=1, list_key=KEY, patch={"baseline_ready": False})
    env["items"] = [str(number) for number in range(1, total + 1)]
    calls = []
    first = poll_fetch.fetch_collection_items
    following = backfill_flow.fetch_hotlist_api_page

    async def initial(**kwargs):
        calls.append((kwargs.get("start", 0), kwargs["count"]))
        return await first(**kwargs)

    async def next_page(**kwargs):
        calls.append((kwargs["start"], kwargs["count"]))
        return await following(**kwargs)

    monkeypatch.setattr(poll_fetch, "fetch_collection_items", initial)
    monkeypatch.setattr(backfill_flow, "fetch_hotlist_api_page", next_page)
    await poll()
    assert filters()["baseline_ready"] is True
    assert filters()["baseline_coverage"] == 40
    assert store.get_seen_in(chat_id=1, list_key=KEY, subject_ids=env["items"]) == set(env["items"][:40])
    assert calls == ([(0, 20)] if total < 20 else [(0, 20), (20, 20)])
    assert env["created"] == []


@pytest.mark.asyncio
async def test_poll_initial_baseline_partial_failure_keeps_not_ready(env, monkeypatch):
    sub({"page_size": 20, "baseline_pages": 2, "auto_rules": {}})
    store.patch_subscription_system_filters(chat_id=1, list_key=KEY, patch={"baseline_ready": False})
    env["items"] = [str(number) for number in range(1, 45)]

    async def failed(**kwargs):
        assert kwargs["start"] == 20
        raise RuntimeError("second page unavailable")

    monkeypatch.setattr(backfill_flow, "fetch_hotlist_api_page", failed)
    await poll()
    assert filters()["baseline_ready"] is False
    assert store.get_seen_in(chat_id=1, list_key=KEY, subject_ids=env["items"]) == set(env["items"][:20])
    assert env["created"] == []


@pytest.mark.asyncio
async def test_real_backfill_usecase_reports_fetched_items(env):
    sub({"auto_rules": {}})
    from services.hotlist.usecases import HotlistUsecase

    result = await HotlistUsecase().backfill_next(chat_id=1, list_key=KEY)
    assert result["fetched"] == 1
    assert result["created_ok"] == 1


@pytest.mark.asyncio
async def test_interleaved_poll_and_backfill_keep_independent_round_status(env, monkeypatch):
    sub({"auto_rules": {}})
    entered, release = asyncio.Event(), asyncio.Event()
    original = poll_auto_create.resolve_and_subscribe

    async def slow(*args, **kwargs):
        entered.set()
        await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(poll_auto_create, "resolve_and_subscribe", slow)
    polling = asyncio.create_task(poll())
    await entered.wait()
    try:
        env["items"] = ["43"]
        result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
        assert result["created_ok"] == 1
    finally:
        release.set()
        await polling
    status = filters()["_hotlist_state"]["status"]
    assert status["created_ok"] == 1, "最近完成轮次应独立计数，不能把补抓和轮询合成2"
    assert status["runs"]["poll"]["created_ok"] == 1
    assert status["runs"]["backfill"]["created_ok"] == 1
    assert status["runs"]["poll"]["run_id"] != status["runs"]["backfill"]["run_id"]


@pytest.mark.asyncio
async def test_interleaved_round_publication_preserves_current_pending_and_monotonic_success(env, monkeypatch):
    sub({"auto_rules": {}})
    from douban_hotlist import pending_store

    monkeypatch.setattr(pending_store, "_now", lambda: env["now"])
    entered, release = asyncio.Event(), asyncio.Event()
    original = poll_auto_create.resolve_and_subscribe

    async def slow(*args, **kwargs):
        entered.set()
        await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(poll_auto_create, "resolve_and_subscribe", slow)
    polling = asyncio.create_task(poll())
    await entered.wait()
    try:
        env.update(items=["43"], now=10000.0)
        await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
        assert filters()["_hotlist_state"]["status"]["last_subscription_success"] == 10000.0

        async def unresolved(*_args, **_kwargs):
            return False, "no_tmdb"

        monkeypatch.setattr(backfill_flow, "resolve_and_subscribe", unresolved)
        env["items"] = ["44"]
        await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY, explicit_start=0)
        env["now"] = 5000.0
    finally:
        release.set()
        await polling
    status = filters()["_hotlist_state"]["status"]
    assert status["created_ok"] == 1
    assert status["last_subscription_success"] == 10000.0
    assert status["pending_count"] == 1
    assert status["reason"] == "no_tmdb"
    assert status["next_retry_ts"] == pending()["44"]["next_retry_ts"]
    assert set(status["runs"]) == {"poll", "backfill"}
    assert status["runs"]["backfill"]["metadata_pending"] == 1


@pytest.mark.asyncio
async def test_legacy_metadata_attempts_do_not_exhaust_real_creation_budget(env):
    sub({"auto_rules": {}})
    for _ in range(12):
        store.upsert_auto_state(list_key=KEY, subject_id="42", prefer_media_type="movie", ok=False, reason="no_tmdb")
    await poll()
    assert env["created"] == ["42"], "旧资料失败不能消耗真实创建许可"
    assert pending() == {}
    state = store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"])["42::movie"]
    assert state["last_ok"] is True
    assert state["attempt_count"] == 13, "保留旧诊断计数，真实预算使用独立许可证据"
    assert "hotlist_create_permits_version" in state["last_reason"], "成功结果也需保留真实许可和旧失败诊断"
    evidence = json.loads(state["last_reason"])
    assert evidence["create_attempts"] == 1
    assert evidence["legacy_attempt_count"] == 12
    assert evidence["legacy_reason"] == "no_tmdb"


def test_real_permit_budget_is_shared_across_users_and_retains_existing_pending_evidence(env):
    from douban_hotlist import pending_store

    for chat_id, attempts in ((1, 5), (2, 6)):
        sub({"auto_rules": {}}, chat_id=chat_id)
        pending_store.put_pending(chat_id=chat_id, list_key=KEY, item=HotlistItem("42", "电影", ""), source="poll")
        pending_store.update_pending(chat_id=chat_id, list_key=KEY, subject_id="42", patch={"create_attempts": attempts})
    for _ in range(12):
        store.upsert_auto_state(list_key=KEY, subject_id="42", prefer_media_type="movie", ok=False, reason="no_tmdb")

    def authorize(chat_id):
        current = store.get_subscription(chat_id=chat_id, list_key=KEY)
        return pending_store.authorize_pending(
            chat_id=chat_id,
            list_key=KEY,
            subject_id="42",
            expected_generation=current["generation"],
            expected_version=current["rules_version"],
            manual=False,
            action="create",
            media_type="movie",
            tmdb_id=42,
        )

    assert authorize(2) is None, "已有 11 次真实许可仍允许第12次"
    store.patch_subscription_filters(chat_id=1, list_key=KEY, patch={"auto_rules": {"strict_meta": False}})
    assert authorize(1) == "create_budget_exhausted"
    assert pending(1)["42"]["create_attempts"] == 5
    assert pending(2)["42"]["create_attempts"] == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("year,created,reason", [(2026, ["42"], ""), (2019, [], "year_min")])
async def test_current_trusted_list_evidence_reassesses_pending_during_metadata_backoff(env, monkeypatch, year, created, reason):
    from douban_hotlist import pending_store

    sub()
    monkeypatch.setattr(pending_store, "_now", lambda: env["now"])
    await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    original = pending()["42"]
    assert original["item"]["year"] is None
    assert original["next_retry_ts"] > env["now"]
    env["api_fields"] = {"year": year, "type": "movie"}

    async def unexpected_detail(*_args, **_kwargs):
        pytest.fail("当前榜单已有足够可信证据，不应再补详情")

    monkeypatch.setattr(resolver, "resolve_subject_meta", unexpected_detail)
    await poll()
    assert env["created"] == created
    assert pending() == {}
    status = filters()["_hotlist_state"]["status"]
    assert status["created_ok"] == len(created)
    assert status["metadata_pending"] == 0
    assert status["rule_rejected"] == bool(reason)
    if reason:
        assert reason in status["reason"]


@pytest.mark.asyncio
@pytest.mark.parametrize("api_fields", [{}, {"year": "", "type": ""}, {"year": 0}, {"year": None}])
async def test_empty_list_fields_and_rank_moves_preserve_pending_backoff(env, monkeypatch, api_fields):
    from douban_hotlist import pending_store

    sub()
    monkeypatch.setattr(pending_store, "_now", lambda: env["now"])
    await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    original = pending()["42"]
    env.update(items=["43", "42"], api_fields=api_fields)

    async def unresolved(*_args, **_kwargs):
        return False, "no_tmdb"

    monkeypatch.setattr(poll_auto_create, "resolve_and_subscribe", unresolved)
    await poll()
    assert pending()["42"] == original


@pytest.mark.asyncio
async def test_new_list_fields_preserve_submitted_retry_backoff_and_admission(env, monkeypatch):
    from douban_hotlist import pending_store

    sub()
    monkeypatch.setattr(pending_store, "_now", lambda: env["now"])
    pending_store.put_pending(chat_id=1, list_key=KEY, item=HotlistItem("42", "原名", "", rank=9), source="backfill")
    pending_store.update_pending(chat_id=1, list_key=KEY, subject_id="42", patch={"create_attempts": 1, "reason": "uncertain", "next_retry_ts": 9000.0})
    original = pending()["42"]
    env["api_fields"] = {"year": 2026, "type": "movie"}
    await poll()
    row = pending()["42"]
    assert row["item"]["year"] == 2026
    assert row["item"]["media_type"] == "movie"
    assert row["item"]["title"] == "原名"
    for field in ("source", "admitted_rank", "admitted_at", "create_attempts", "metadata_attempts", "next_retry_ts", "reason"):
        assert row[field] == original[field]
    assert env["created"] == []


@pytest.mark.asyncio
async def test_new_rejecting_list_evidence_during_resolver_is_checked_before_post(env, monkeypatch):
    from douban_hotlist import pending_store

    sub({"auto_rules": {"year_min": 2020, "strict_meta": False}})
    entered, release = asyncio.Event(), asyncio.Event()
    original = poll_auto_create.resolve_and_subscribe

    async def slow(*args, **kwargs):
        entered.set()
        await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(poll_auto_create, "resolve_and_subscribe", slow)
    worker = asyncio.create_task(poll())
    await entered.wait()
    try:
        current = store.get_subscription(chat_id=1, list_key=KEY)
        pending_store.refresh_pending_items(
            chat_id=1, list_key=KEY, items=[HotlistItem("42", "电影42", "", year=2019, media_type="movie")], expected_generation=current["generation"]
        )
    finally:
        release.set()
        await worker
    assert env["created"] == [], "真实POST前必须重查异步解析期间补入的拒绝证据"
    assert pending() == {}
    assert filters()["_hotlist_state"]["status"]["rule_rejected"] == 1


def test_shared_exhausted_permit_evidence_survives_removing_old_pending(env):
    from douban_hotlist import pending_store

    for chat_id in (1, 2):
        sub({"auto_rules": {}}, chat_id=chat_id)
        pending_store.put_pending(chat_id=chat_id, list_key=KEY, item=HotlistItem("42", "电影", ""), source="poll")
    pending_store.update_pending(chat_id=1, list_key=KEY, subject_id="42", patch={"create_attempts": 12})
    current = store.get_subscription(chat_id=2, list_key=KEY)

    def authorize():
        return pending_store.authorize_pending(
            chat_id=2,
            list_key=KEY,
            subject_id="42",
            expected_generation=current["generation"],
            expected_version=current["rules_version"],
            manual=False,
            action="create",
            media_type="movie",
            tmdb_id=42,
        )

    assert authorize() == "create_budget_exhausted"
    pending_store.remove_pending(chat_id=1, list_key=KEY, subject_id="42")
    assert authorize() == "create_budget_exhausted", "共享已证实预算不能随旧用户待办删除而丢失"


def test_list_refresh_preserves_trusted_fields_and_original_admission(env):
    from douban_hotlist import pending_store

    sub()
    pending_store.put_pending(
        chat_id=1, list_key=KEY, item=HotlistItem("42", "原名", "原地址", rating=9.0, rank=8, year=2024, media_type="movie"), source="backfill"
    )
    original = pending()["42"]
    current = store.get_subscription(chat_id=1, list_key=KEY)
    pending_store.refresh_pending_items(
        chat_id=1,
        list_key=KEY,
        items=[HotlistItem("42", "新名", "新地址", rating=5.0, rank=1, year=2019, media_type="tv")],
        expected_generation=current["generation"],
    )
    assert pending()["42"] == original


@pytest.mark.asyncio
async def test_legacy_false_exhaustion_pending_recovers_without_new_list_evidence(env):
    from douban_hotlist import pending_store

    sub({"auto_rules": {}})
    for _ in range(12):
        store.upsert_auto_state(list_key=KEY, subject_id="42", prefer_media_type="movie", ok=False, reason="no_tmdb")
    pending_store.put_pending(chat_id=1, list_key=KEY, item=HotlistItem("42", "电影42", "https://movie.douban.com/subject/42/", rank=1), source="poll")
    pending_store.update_pending(chat_id=1, list_key=KEY, subject_id="42", patch={"reason": "create_budget_exhausted", "next_retry_ts": None})
    env["failure"] = True
    await poll()
    assert env["created"] == ["42"], "旧元数据计数导致的假耗尽必须能从已持久化待办恢复"
    assert pending() == {}


def _seed_legacy_real_pending(attempts=12, *, shared_success=False):
    from douban_hotlist import pending_store

    for chat_id in (1, 2):
        sub({"auto_rules": {}}, chat_id=chat_id)
        pending_store.put_pending(chat_id=chat_id, list_key=KEY, item=HotlistItem("42", "电影42", "", year=2026, media_type="movie"), source="poll")
    pending_store.update_pending(chat_id=1, list_key=KEY, subject_id="42", patch={"create_attempts": attempts})
    for _ in range(attempts):
        store.upsert_auto_state(list_key=KEY, subject_id="42", prefer_media_type="movie", ok=shared_success, reason="submitted")


def _second_user_permit():
    from douban_hotlist import pending_store

    current = store.get_subscription(chat_id=2, list_key=KEY)
    return pending_store.authorize_pending(
        chat_id=2,
        list_key=KEY,
        subject_id="42",
        expected_generation=current["generation"],
        expected_version=current["rules_version"],
        manual=False,
        action="create",
        media_type="movie",
        tmdb_id=42,
    )


@pytest.mark.asyncio
async def test_normal_consumer_preserves_legacy_real_budget_before_rule_rejection_removes_pending(env):
    from douban_hotlist.pending_flow import consume_pending

    _seed_legacy_real_pending()
    current = store.get_subscription(chat_id=1, list_key=KEY)
    result = await consume_pending(chat_id=1, list_key=KEY, subject_id="42", generation=current["generation"], resolver=poll_auto_create.resolve_and_subscribe)
    assert result["reason"] == "create_budget_exhausted"
    state = store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"])["42::movie"]
    evidence = json.loads(state["last_reason"])
    assert evidence["create_attempts"] == 12
    assert evidence["legacy_attempt_count"] == 12
    assert evidence["legacy_reason"] == "submitted"
    assert state["attempt_count"] == 12
    store.patch_subscription_filters(chat_id=1, list_key=KEY, patch={"auto_rules": {"year_min": 2030}})
    result = await consume_pending(chat_id=1, list_key=KEY, subject_id="42", generation=current["generation"], resolver=poll_auto_create.resolve_and_subscribe)
    assert result["category"] == "rule_rejected"
    assert pending(1) == {}
    assert _second_user_permit() == "create_budget_exhausted", "真实consumer提前终止也必须保留旧真实12次预算"
    assert env["created"] == []


@pytest.mark.parametrize("transition", ["remove_pending", "delete_subscription", "patch_media", "upsert_media"])
def test_legacy_real_budget_survives_pending_or_subscription_removal_and_media_rule_change(env, transition):
    from douban_hotlist import pending_store

    _seed_legacy_real_pending()
    if transition == "remove_pending":
        pending_store.remove_pending(chat_id=1, list_key=KEY, subject_id="42")
    elif transition == "delete_subscription":
        store.delete_subscription(chat_id=1, list_key=KEY)
    elif transition == "patch_media":
        store.patch_subscription_filters(chat_id=1, list_key=KEY, patch={"auto_rules": {"media": "tv"}})
        pending_store.remove_pending(chat_id=1, list_key=KEY, subject_id="42")
    else:
        store.upsert_subscription(chat_id=1, list_key=KEY, filters={"auto_rules": {"media": "tv"}})
        pending_store.remove_pending(chat_id=1, list_key=KEY, subject_id="42")
    assert _second_user_permit() == "create_budget_exhausted", "旧真实预算必须在证据失去旧身份关联前保全"


@pytest.mark.asyncio
async def test_legacy_real_budget_preservation_keeps_shared_success(env):
    from douban_hotlist.pending_flow import consume_pending

    _seed_legacy_real_pending(shared_success=True)
    current = store.get_subscription(chat_id=1, list_key=KEY)
    result = await consume_pending(chat_id=1, list_key=KEY, subject_id="42", generation=current["generation"], resolver=poll_auto_create.resolve_and_subscribe)
    assert result["category"] == "already_subscribed"
    assert _second_user_permit() == "already_subscribed"
    assert store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"])["42::movie"]["last_ok"] is True


@pytest.mark.parametrize("converted", [False, True])
def test_permit_preservation_skips_ledger_queries_without_unconverted_real_history(env, converted):
    from douban_hotlist import pending_store

    _seed_legacy_real_pending(attempts=0)
    current = filters()
    row = current["_hotlist_state"]["pending"]["42"]
    if converted:
        row.update(create_attempts=12, permit_ledger_saved=True)
    statements = []
    with sqlite3.connect(db._db_path()) as connection:
        connection.set_trace_callback(statements.append)
        pending_store.preserve_pending_permits(connection, filters=current, list_key=KEY)
    assert statements == [], "零真实历史或已转换条目不应触发逐项ledger查询或全订阅扫描"


def test_permit_preservation_rolls_back_with_failed_rule_save(env, monkeypatch):
    from douban_hotlist import store_subscription_ops

    _seed_legacy_real_pending()

    def failed(*_args, **_kwargs):
        raise sqlite3.OperationalError("rule commit unavailable")

    monkeypatch.setattr(store_subscription_ops, "_save_filters", failed)
    with pytest.raises(sqlite3.OperationalError):
        store.patch_subscription_filters(chat_id=1, list_key=KEY, patch={"auto_rules": {"media": "tv"}})
    state = store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"])["42::movie"]
    assert state["last_reason"] == "submitted"
    assert pending(1)["42"].get("permit_ledger_saved") is not True
    assert filters()["auto_rules"] == {}


def test_real_permit_budget_is_isolated_by_mediahelp_instance(env, monkeypatch):
    from douban_hotlist import pending_store
    from forward_bridge import config

    endpoint = ["https://mediahelp-a.invalid"]
    monkeypatch.setattr(config, "get_mediahelp_base", lambda: endpoint[0])
    _seed_legacy_real_pending(attempts=0)
    for _ in range(12):
        assert _second_user_permit() is None
    assert _second_user_permit() == "create_budget_exhausted"
    endpoint[0] = "https://mediahelp-b.invalid"
    assert _second_user_permit() is None, "A 的真实许可不能占用 B 的预算"
    endpoint[0] = "https://mediahelp-a.invalid"
    pending_store.remove_pending(chat_id=2, list_key=KEY, subject_id="42")
    pending_store.put_pending(chat_id=2, list_key=KEY, item=HotlistItem("42", "电影42", ""), source="poll")
    assert _second_user_permit() == "create_budget_exhausted", "切回 A、移除并重建待办不能清零其真实许可"


def test_unscoped_v1_real_permits_remain_reserved_after_instance_upgrade(env, monkeypatch):
    from forward_bridge import config

    _seed_legacy_real_pending(attempts=0)
    evidence = {"hotlist_create_permits_version": 1, "create_attempts": 12, "legacy_attempt_count": 12, "legacy_reason": "submitted"}
    with sqlite3.connect(db._db_path()) as conn:
        conn.execute(
            "INSERT INTO douban_hotlist_auto_state_v2(list_key,subject_id,prefer_media_type,attempt_count,last_ok,last_reason) VALUES(?,?,?,12,0,?)",
            (KEY, "42", "movie", json.dumps(evidence)),
        )
    monkeypatch.setattr(config, "get_mediahelp_base", lambda: "https://mediahelp-a.invalid")
    assert _second_user_permit() == "create_budget_exhausted", "无实例身份的旧真实许可只能保守保留，不能当作元数据失败清零"


def test_compat_auto_state_writer_records_current_instance_without_losing_other_success(env, monkeypatch):
    endpoint = ["https://mediahelp-a.invalid"]
    from forward_bridge import config

    monkeypatch.setattr(config, "get_mediahelp_base", lambda: endpoint[0])
    store.upsert_auto_state(list_key=KEY, subject_id="42", prefer_media_type="movie", ok=True, reason="created")
    assert store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"])["42::movie"]["last_ok"] is True
    endpoint[0] = "https://mediahelp-b.invalid"
    assert store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"])["42::movie"]["last_ok"] is False
    store.upsert_auto_state(list_key=KEY, subject_id="42", prefer_media_type="movie", ok=False, reason="no_tmdb")
    endpoint[0] = "https://mediahelp-a.invalid"
    assert store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"])["42::movie"]["last_ok"] is True


def test_v1_permit_upgrade_retains_larger_proven_pending_history(env):
    _seed_legacy_real_pending(attempts=12)
    evidence = {"hotlist_create_permits_version": 1, "create_attempts": 5, "legacy_attempt_count": 12, "legacy_reason": "submitted"}
    with sqlite3.connect(db._db_path()) as conn:
        conn.execute(
            "UPDATE douban_hotlist_auto_state_v2 SET last_reason=? WHERE list_key=? AND subject_id=? AND prefer_media_type=?",
            (json.dumps(evidence), KEY, "42", "movie"),
        )
    assert _second_user_permit() == "create_budget_exhausted", "升级旧许可证据不能覆盖其它用户待办里更大的真实历史"
