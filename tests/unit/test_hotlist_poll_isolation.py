"""热榜单用户失败、扩大基线和切换服务时的轮询回归。"""

import pytest

from douban_hotlist import backfill_flow, poll_auto_create, poll_fetch, store
from douban_hotlist.models import HotlistItem
from tests.unit.test_hotlist_pending_reliability import KEY, filters, pending, poll, sub
from tests.unit.test_hotlist_pending_reliability import env as pending_environment
from tg_bot.storage import db

env = pending_environment


@pytest.mark.asyncio
async def test_full_pending_queue_does_not_block_next_subscriber(env):
    for chat in (1, 2):
        sub({"auto_rules": {}}, chat_id=chat)
    target = {"chat_id": 1, "list_key": KEY}
    version = store.get_subscription(**target)["rules_version"]

    def fill(_conn, data):
        data["_hotlist_state"]["pending"] = {
            str(i): {"item": HotlistItem(str(i), "Old", "").to_dict(), "rules_version": version, "next_retry_ts": 1e12} for i in range(1000, 2000)
        }

    store.mutate_subscription_filters(**target, mutator=fill)
    await poll()
    assert store.get_seen_in(**target, subject_ids=["42"]) == set()
    assert filters()["_hotlist_state"]["status"]["runs"]["poll"]["reason"] == "pending_capacity"
    assert store.get_seen_in(chat_id=2, list_key=KEY, subject_ids=["42"]) == {"42"}
    assert env["created"] == ["42"]


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [False, True])
async def test_expansion_only_baselines_the_observed_window(env, monkeypatch, legacy):
    target = {"chat_id": 1, "list_key": KEY}
    env["items"] = [str(n) for n in range(1, 51)]
    sub({"sub_policy": "new_only", "page_size": 20, "auto_rules": {}})
    if legacy:
        store.add_seen_many(**target, subject_ids=env["items"][:20], source="baseline")
        store.patch_subscription_system_filters(**target, patch={"baseline_ready": True})
        store.patch_subscription_filters(**target, patch={"page_size": 50})
    else:
        store.patch_subscription_system_filters(**target, patch={"baseline_ready": False})
        await poll()
        fetch = poll_fetch.fetch_collection_items

        async def expand_during_fetch(**kwargs):
            store.patch_subscription_filters(**target, patch={"auto_rules": {"auto_top_n": 50}})
            return await fetch(**kwargs)

        monkeypatch.setattr(poll_fetch, "fetch_collection_items", expand_during_fetch)
        await poll()
        assert filters()["baseline_coverage"] == 20
    await poll()
    assert env["created"] == []
    assert filters()["baseline_coverage"] == 50
    env["items"][42] = "99"
    await poll()
    assert env["created"] == ["99"]


@pytest.mark.asyncio
async def test_rejected_off_list_row_honors_rule_change_at_commit(env, monkeypatch):
    from douban_hotlist import pending_store

    sub({"auto_rules": {"year_min": 2030}})
    target = {"chat_id": 1, "list_key": KEY}
    pending_store.put_pending(**target, item=HotlistItem("42", "Film", "", rank=1, year=2026, media_type="movie"), source="backfill")
    env["items"] = []
    finish = pending_store.finish_pending

    def change_before_commit(**kwargs):
        if kwargs["category"] == "rule_rejected":
            store.patch_subscription_filters(**target, patch={"auto_rules": {"year_min": 2020}})
        return finish(**kwargs)

    monkeypatch.setattr(pending_store, "finish_pending", change_before_commit)
    await poll()
    await poll()
    assert env["created"] == ["42"]


@pytest.mark.asyncio
async def test_poll_seen_retention_runs_inside_new_writer(env, monkeypatch):
    from douban_hotlist import store_seen_auto_ops

    sub({"auto_rules": {}})
    monkeypatch.setattr(store_seen_auto_ops, "_LAST_SEEN_GC_TS", 0.0)
    db._with_retry(
        lambda c: c.execute(
            "INSERT INTO douban_hotlist_seen(chat_id,list_key,subject_id,first_seen_ts,source) VALUES(?,?,?,?,?)", (1, KEY, "old", 1.0, "baseline")
        )
    )
    await poll()
    assert store.get_seen_in(chat_id=1, list_key=KEY, subject_ids=["old", "42"]) == {"42"}


@pytest.mark.asyncio
async def test_full_seen_table_keeps_active_baseline_and_advances_other_users(env, monkeypatch):
    import time

    from settings import runtime

    for chat in (1, 2):
        sub({"auto_rules": {}}, chat_id=chat)
    monkeypatch.setattr(type(runtime.get_settings()), "HOTLIST_SEEN_MAX_PER_SUB", 2, raising=False)
    db._with_retry(
        lambda c: c.executemany(
            "INSERT INTO douban_hotlist_seen(chat_id,list_key,subject_id,first_seen_ts,source) VALUES(?,?,?,?,?)",
            [(1, KEY, "41", time.time() - 100, "baseline"), (1, KEY, "40", time.time() - 50, "baseline")],
        )
    )
    env["items"] = ["41", "42"]
    await poll()
    assert store.get_seen_in(chat_id=1, list_key=KEY, subject_ids=["40", "41", "42"]) == {"41", "42"}
    assert store.get_seen_in(chat_id=2, list_key=KEY, subject_ids=["41", "42"]) == {"41", "42"}
    env["items"].append("43")
    result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=KEY)
    assert result["ok"] and filters()["backfill_cursor"] == result["next_cursor"]
    assert len(store.get_seen_in(chat_id=1, list_key=KEY, subject_ids=env["items"])) == 2


@pytest.mark.asyncio
async def test_hotlist_finish_does_not_assign_a_late_success_to_new_instance(env, monkeypatch):
    from forward_bridge import config
    from forward_bridge.subscription_mutation import before_subscription_mutation

    endpoint = ["https://a.invalid"]
    monkeypatch.setattr(config, "get_mediahelp_base", lambda: endpoint[0])
    sub({"auto_rules": {}})

    async def switch_after_send(sid, **kwargs):
        before_subscription_mutation("create", "movie", int(sid))
        env["created"].append(endpoint[0])
        endpoint[0] = "https://b.invalid"
        return True, "created"

    monkeypatch.setattr(poll_auto_create, "resolve_and_subscribe", switch_after_send)
    await poll()
    assert "42" in pending()
    assert not store.get_auto_state_bulk(list_key=KEY, subject_ids=["42"])["42::movie"]["last_ok"]
    await poll()
    assert env["created"] == ["https://a.invalid", "https://b.invalid"]
    assert not pending()
