"""恢复预览与真实热榜→resolver→forward_bridge 故障恢复链。"""

from __future__ import annotations

import copy
import json
import subprocess
import sys

import pytest


def preview_fixture():
    subscriptions = [
        {
            "chat_id": 1,
            "list_key": "movie_hot",
            "filters": {
                "auto_rules": {"year_min": 2020, "media": "movie"},
                "_hotlist_state": {
                    "pending": {"pending": {"item": {"subject_id": "pending", "title": "待重试", "year": 2026, "media_type": "movie"}, "admitted_rank": 2}}
                },
            },
        }
    ]
    snapshots = {
        "movie_hot": {
            "items": [
                {"subject_id": "old", "title": "旧片", "year": 2012, "media_type": "movie"},
                {"subject_id": "new", "title": "新片", "year": 2026, "media_type": "movie"},
                {"subject_id": "unknown", "title": "未知", "media_type": "movie"},
                {"subject_id": "done", "title": "成功", "year": 2026, "media_type": "movie"},
                {"subject_id": "wrong", "title": "错配", "year": 2026, "media_type": "movie"},
            ]
        }
    }
    states = [
        {"list_key": "movie_hot", "subject_id": "done", "prefer_media_type": "movie", "last_ok": True},
        {
            "list_key": "movie_hot",
            "subject_id": "wrong",
            "prefer_media_type": "movie",
            "last_ok": True,
            "resolved_identity": {"year": 2012, "media_type": "movie"},
        },
    ]
    return {"subscriptions": subscriptions, "snapshots": snapshots, "states": states, "token": "never-output-this"}


def test_preview_is_pure_and_classifies_only_available_evidence():
    from tools.hotlist_recovery_preview import build_recovery_preview

    data = preview_fixture()
    before = copy.deepcopy(data)
    rows = build_recovery_preview(data["subscriptions"], data["snapshots"], data["states"])
    categories = {row["subject_id"]: row["category"] for row in rows}
    assert categories == {"old": "明确拒绝", "new": "可重评", "unknown": "未知", "done": "已成功", "wrong": "疑似错配", "pending": "可重评"}
    assert data == before
    assert all(set(row) == {"subject_id", "list_key", "chat_id", "category", "reasons"} for row in rows)
    assert "never-output-this" not in json.dumps(rows)


def test_preview_reads_native_store_snapshot(real_stack):
    from douban_hotlist import store
    from douban_hotlist.models import HotlistItem
    from tools.hotlist_recovery_preview import build_recovery_preview

    seed_stack_subscription()
    items = [HotlistItem("101", "New", "", year=2026, media_type="movie"), HotlistItem("102", "Old", "", year=2012, media_type="movie")]
    store.update_snapshot_success(list_key="movie_hot", list_title="Fixture", items=items, items_hash="example")
    native = store.get_snapshot("movie_hot")
    expected = [("101", "可重评"), ("102", "明确拒绝")]
    for export in ({"movie_hot": native}, [native], {"movie_hot": {"items": native["last_items"]}}):
        assert [(r["subject_id"], r["category"]) for r in build_recovery_preview(store.list_subscriptions(), export, [])] == expected


def test_preview_only_accepts_success_for_the_exported_instance():
    from tools.hotlist_recovery_preview import build_recovery_preview

    sub = {"list_key": "movie_hot", "chat_id": 1, "filters": {}}
    snapshot = {"movie_hot": {"last_items": [{"subject_id": "101", "title": "Film", "media_type": "movie"}]}}
    state = {"list_key": "movie_hot", "subject_id": "101", "prefer_media_type": "movie", "last_ok": True}
    state["last_reason"] = json.dumps({"hotlist_create_permits_version": 1, "instances": {"A": {"last_ok": True}}})

    def classify():
        return build_recovery_preview([sub], snapshot, [state])[0]["category"]

    assert classify() == "未知"
    state["instance_key"] = "B"
    assert classify() == "可重评"
    state["instance_key"] = "A"
    assert classify() == "已成功"


def test_preview_preserves_unknown_context_and_strong_preference():
    from tools.hotlist_recovery_preview import build_recovery_preview

    data = preview_fixture()
    data["states"][0]["prefer_media_type"] = ""
    rows = build_recovery_preview(data["subscriptions"], data["snapshots"], data["states"])
    assert next(row for row in rows if row["subject_id"] == "done")["category"] == "可重评"
    data["subscriptions"][0].pop("filters")
    rows = build_recovery_preview(data["subscriptions"], data["snapshots"], data["states"])
    assert all(row["category"] == "未知" for row in rows)


def test_preview_cli_requires_paths_and_protects_input_symlink_and_hardlink(tmp_path):
    source = tmp_path / "input.json"
    output = tmp_path / "preview.json"
    source.write_text(json.dumps(preview_fixture(), ensure_ascii=False), encoding="utf-8")
    original = source.read_bytes()
    base = [sys.executable, "-m", "tools.hotlist_recovery_preview"]
    missing = subprocess.run(base, capture_output=True, text=True)
    assert missing.returncode != 0
    assert "--input" in missing.stderr and "--output" in missing.stderr
    done = subprocess.run(base + ["--input", str(source), "--output", str(output)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert len(json.loads(output.read_text())) == 6
    symlink = tmp_path / "input-link.json"
    symlink.symlink_to(source)
    hardlink = tmp_path / "input-hardlink.json"
    hardlink.hardlink_to(source)
    for target in (source, symlink, hardlink):
        denied = subprocess.run(base + ["--input", str(source), "--output", str(target)], capture_output=True, text=True)
        assert denied.returncode != 0
        assert source.read_bytes() == original


@pytest.fixture
def real_stack(tmp_path, monkeypatch):
    from core.storage import blob_store
    from forward_bridge import auth_state, sub_cache, subscription_coordination, subscription_receipts
    from integrations.tmdb_match import search
    from settings.runtime import reload_settings, set_settings
    from tg_bot.storage import db, schema

    monkeypatch.setenv("TG_BOT_DB_PATH", str(tmp_path / "integration.db"))
    monkeypatch.setenv("KV_STORE_BACKEND", "memory")
    monkeypatch.setenv("TMDB_API_KEY", "local-fixture-key")
    monkeypatch.setenv("MEDIAHELP_TOKEN", "local-fixture-token")
    monkeypatch.setenv("DOUBAN_PROXY_URL", "")
    monkeypatch.setenv("TMDB_ENABLE_DUAL_LANGUAGE_SEARCH", "false")
    monkeypatch.setenv("TMDB_SEARCH_MAX_PAGES", "1")
    set_settings(None)
    reload_settings()
    monkeypatch.setattr(auth_state, "_GLOBAL_STATE", auth_state.MediaHelpAuthState())
    auth_state.get_mediahelp_state().init_runtime(load_disk=False, load_settings=True)
    monkeypatch.setattr(blob_store, "_ASYNC_KV_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_ASYNC_KV_SINGLETON_KEY", None)
    monkeypatch.setattr(subscription_coordination, "coordination_root", lambda: tmp_path / "receipts")
    monkeypatch.setattr(subscription_receipts, "coordination_root", lambda: tmp_path / "receipts")
    sub_cache.SUB_CACHE.clear()
    search._SEARCH_CACHE.clear()
    db.close_db()
    db._DB_INITIALIZED = False
    db._DB_INITIALIZED_FOR = ""
    schema.init_db()
    yield tmp_path
    db.close_db()
    db._DB_INITIALIZED = False
    db._DB_INITIALIZED_FOR = ""
    sub_cache.SUB_CACHE.clear()
    search._SEARCH_CACHE.clear()


def make_http_transport(state):
    import httpx

    async def transport(request):
        state["http"].append(str(request.url))
        if "/subject_collection/" in request.url.path:
            start, count = int(request.url.params.get("start", 0)), int(request.url.params.get("count", 20))
            return httpx.Response(200, json={"subject_collection": {"name": "Integration films"}, "items": state["items"][start : start + count]})
        if "/subject/" in request.url.path:
            if state.get("challenge"):
                return httpx.Response(429, headers={"Retry-After": "1"}, text="rate limited")
            year = state.get("detail_year")
            metadata = {"@type": "Movie", "name": "Hidden Signal"}
            if year is not None:
                metadata["datePublished"] = f"{year}-01-01"
            return httpx.Response(200, text='<div id="info"></div><script type="application/ld+json">' + json.dumps(metadata) + "</script>")
        if "/search/" in request.url.path:
            title = request.url.params.get("query")
            number = {"Future Signal": 1101, "Hidden Signal": 1103}[title]
            return httpx.Response(
                200, json={"results": [{"id": number, "title": title, "media_type": "movie", "release_date": "2026-01-01", "vote_count": 200}]}
            )
        raise AssertionError(f"unexpected HTTP endpoint: {request.url.host}{request.url.path}")

    return transport


async def install_external_transports(monkeypatch, state):
    from types import SimpleNamespace

    import httpx

    from douban_hotlist import backfill_flow, client, pending_store, resolver_context_ops
    from douban_hotlist.request_control import get_request_control
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import sub_cache
    from forward_bridge.subscription_events import SubscriptionEvents
    from integrations.tmdb_match import search

    cl = httpx.AsyncClient(transport=httpx.MockTransport(make_http_transport(state)))

    async def get_client():
        return cl

    monkeypatch.setattr(client, "get_http_client", get_client)
    monkeypatch.setattr(search, "get_http_client", get_client)
    monkeypatch.setattr(resolver_context_ops, "time", SimpleNamespace(time=lambda: state["wall"]))
    monkeypatch.setattr(pending_store, "_now", lambda: state["wall"])
    get_request_control().clock = lambda: state["mono"]

    async def listing(*, strict=False):
        return copy.deepcopy(list(state["remote"].values()))

    async def defaults():
        callback = state.get("during_prepare")
        if callback:
            callback()
        return {}

    async def meta(name, media_type, *, prefer_tmdb_id, **kwargs):
        return {"id": prefer_tmdb_id, "title": name, "poster_path": "/fixture.jpg"}

    async def post(method, url, **kwargs):
        assert method == "POST"
        body = kwargs["json"]
        number, media = int(body["tmdb_id"]), body["media_type"]
        state["posts"].append((media, number))
        uuid = f"{media}-{number}"
        state["remote"][(media, number)] = {"uuid": uuid, "params": copy.deepcopy(body)}
        return 200, {"code": 0, "data": {"uuid": uuid}}, "", "created"

    async def notify(*_args, **_kwargs):
        pass

    async def event(_self, kind, _payload, **_kwargs):
        state["events"].append(kind)

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    monkeypatch.setattr(gateway, "mh_get_defaults", defaults)
    monkeypatch.setattr(gateway, "mh_search_media_by_name", meta)
    monkeypatch.setattr(gateway, "mh_request_json", post)
    monkeypatch.setattr(backfill_flow, "tg_send_message", notify)
    monkeypatch.setattr(SubscriptionEvents, "emit_success", event)
    monkeypatch.setattr(SubscriptionEvents, "emit_failure", event)
    return cl


def stack_state():
    return {
        "items": [
            {"id": "101", "title": "Future Signal", "year": 2026, "type": "movie"},
            {"id": "102", "title": "Old Signal", "year": 2012, "type": "movie"},
            {"id": "103", "title": "Hidden Signal", "type": "movie"},
        ],
        "detail_year": None,
        "wall": 1000.0,
        "mono": 0.0,
        "http": [],
        "posts": [],
        "remote": {},
        "events": [],
    }


def seed_stack_subscription(chat_id=1, rules=None):
    from douban_hotlist import store

    store.upsert_subscription(chat_id=chat_id, list_key="movie_hot", filters={"auto_rules": rules or {"year_min": 2020, "media": "movie"}})


def stack_pending(chat_id=1):
    from douban_hotlist import store

    sub = store.get_subscription(chat_id=chat_id, list_key="movie_hot")
    return (sub["filters"].get("_hotlist_state") or {}).get("pending") or {}


@pytest.mark.asyncio
async def test_real_stack_two_rules_accept_reject_and_retry_after_cooldown(real_stack, monkeypatch):
    from douban_hotlist.backfill_flow import run_backfill_next_page
    from douban_hotlist.poller_flow import run_process_one_list
    from douban_hotlist.utils import canonical_list_url

    state = stack_state()
    cl = await install_external_transports(monkeypatch, state)
    try:
        seed_stack_subscription()
        first = await run_backfill_next_page(chat_id=1, list_key="movie_hot")
        assert (first["created_ok"], first["rule_rejected"], first["metadata_pending"]) == (1, 1, 1)
        assert state["posts"] == [("movie", 1101)]
        seed_stack_subscription(2, {"year_min": 2020, "media": "tv"})
        second = await run_backfill_next_page(chat_id=2, list_key="movie_hot")
        assert second["rule_rejected"] == 3
        assert stack_pending(2) == {}
        state.update(wall=2000.0, mono=2000.0, challenge=True)
        await run_process_one_list(list_key="movie_hot", list_url=canonical_list_url("movie_hot"))
        assert "103" in stack_pending()
        assert stack_pending()["103"]["create_attempts"] == 0
        state.update(wall=10000.0, mono=10000.0, challenge=False, detail_year=2026, items=[])
        await run_process_one_list(list_key="movie_hot", list_url=canonical_list_url("movie_hot"))
        assert state["posts"] == [("movie", 1101), ("movie", 1103)]
        assert stack_pending() == {}
        assert state["events"].count("created") == 2
    finally:
        await cl.aclose()


@pytest.mark.asyncio
async def test_real_stack_rule_save_before_post_releases_unsubmitted_intent(real_stack, monkeypatch):
    from douban_hotlist import store
    from douban_hotlist.backfill_flow import run_backfill_next_page
    from forward_bridge.subscription_receipts import load_state

    state = stack_state()
    state["items"] = state["items"][:1]
    cl = await install_external_transports(monkeypatch, state)
    seed_stack_subscription()
    state["during_prepare"] = lambda: store.patch_subscription_filters(chat_id=1, list_key="movie_hot", patch={"auto_rules": {"year_min": 2030}})
    try:
        result = await run_backfill_next_page(chat_id=1, list_key="movie_hot")
        assert result["rule_rejected"] == 1
        assert state["posts"] == []
        assert load_state("movie", 1101) is None
        assert store.get_auto_state_bulk(list_key="movie_hot", subject_ids=["101"]) == {}
    finally:
        await cl.aclose()


@pytest.mark.asyncio
async def test_real_stack_external_success_local_failure_restart_uses_remote_identity(real_stack, monkeypatch):
    import sqlite3

    from douban_hotlist import store, store_subscription_ops
    from douban_hotlist.backfill_flow import run_backfill_next_page
    from douban_hotlist.poller_flow import run_process_one_list
    from douban_hotlist.utils import canonical_list_url
    from forward_bridge import sub_cache
    from forward_bridge.subscription_receipts import load_state
    from tg_bot.storage import db, schema

    state = stack_state()
    state["items"] = state["items"][:1]
    cl = await install_external_transports(monkeypatch, state)
    seed_stack_subscription()
    save = store_subscription_ops._save_filters
    failed = False

    def fail_receipt(conn, **kwargs):
        nonlocal failed
        state = kwargs["filters"].get("_hotlist_state") or {}
        success = conn.execute(
            "SELECT last_ok FROM douban_hotlist_auto_state_v2 WHERE list_key='movie_hot' AND subject_id='101' AND prefer_media_type='movie'"
        ).fetchone()
        if not failed and "101" not in (state.get("pending") or {}) and success and success[0]:
            failed = True
            raise sqlite3.OperationalError("local result commit failed")
        return save(conn, **kwargs)

    monkeypatch.setattr(store_subscription_ops, "_save_filters", fail_receipt)
    try:
        first = await run_backfill_next_page(chat_id=1, list_key="movie_hot")
        assert first["reason"] == "STATE_WRITE_FAILED"
        assert state["posts"] == [("movie", 1101)]
        assert load_state("movie", 1101)["state"] == "confirmed"
        assert stack_pending()["101"]["create_attempts"] == 1
        db.close_db()
        db._DB_INITIALIZED = False
        db._DB_INITIALIZED_FOR = ""
        schema.init_db()
        sub_cache.SUB_CACHE.clear()
        state.update(wall=10000.0, mono=10000.0, items=[])
        await run_process_one_list(list_key="movie_hot", list_url=canonical_list_url("movie_hot"))
        assert state["posts"] == [("movie", 1101)]
        assert stack_pending() == {}
        assert state["events"] == ["created", "already_subscribed"]
        shared = store.get_auto_state_bulk(list_key="movie_hot", subject_ids=["101"])["101::movie"]
        assert shared["last_ok"] is True and shared["attempt_count"] == 1
    finally:
        await cl.aclose()


@pytest.mark.asyncio
async def test_preview_on_exported_real_state_does_not_write_business_database(real_stack, monkeypatch):
    from douban_hotlist import store
    from douban_hotlist.backfill_flow import run_backfill_next_page
    from tools.hotlist_recovery_preview import build_recovery_preview

    state = stack_state()
    cl = await install_external_transports(monkeypatch, state)
    seed_stack_subscription()
    try:
        await run_backfill_next_page(chat_id=1, list_key="movie_hot")
        subscriptions = store.list_subscriptions()
        from douban_hotlist.models import HotlistItem

        snapshot = {"movie_hot": {"items": [HotlistItem("101", "Future Signal", "", year=2026, media_type="movie").to_dict()]}}
        raw_states = store.get_auto_state_bulk(list_key="movie_hot", subject_ids=["101"])
        states = [{"list_key": "movie_hot", "subject_id": "101", "prefer_media_type": "movie", **raw_states["101::movie"]}]
        files = list(real_stack.glob("integration.db*"))
        before = {path.name: path.read_bytes() for path in files}
        export_before = copy.deepcopy(subscriptions)
        rows = build_recovery_preview(subscriptions, snapshot, states)
        assert next(row for row in rows if row["subject_id"] == "101")["category"] == "已成功"
        assert next(row for row in rows if row["subject_id"] == "103")["category"] == "未知"
        assert subscriptions == export_before
        assert {path.name: path.read_bytes() for path in files} == before
    finally:
        await cl.aclose()


def test_preview_preserves_rule_uncertainty_and_avoids_season_year_false_alarm():
    from tools.hotlist_recovery_preview import build_recovery_preview

    subscriptions = [{"chat_id": 1, "list_key": "tv_hot", "filters": {"auto_rules": {"media": "tv", "strict_meta": False, "year_min": 2020}}}]
    snapshots = {
        "tv_hot": {
            "items": [
                {"subject_id": "unknown", "title": "Missing year", "media_type": "tv"},
                {"subject_id": "season", "title": "Show 第二季", "year": 2026, "media_type": "tv"},
            ]
        }
    }
    states = [
        {"list_key": "tv_hot", "subject_id": "season", "prefer_media_type": "tv", "last_ok": True, "resolved_identity": {"year": 2012, "media_type": "tv"}}
    ]
    rows = build_recovery_preview(subscriptions, snapshots, states)
    assert next(row for row in rows if row["subject_id"] == "unknown")["category"] == "未知"
    assert next(row for row in rows if row["subject_id"] == "season")["category"] == "已成功"


@pytest.mark.asyncio
async def test_hotlist_success_is_scoped_to_mediahelp_instance(real_stack, monkeypatch):
    import sqlite3

    from douban_hotlist import store
    from douban_hotlist.backfill_flow import run_backfill_next_page
    from forward_bridge import config, sub_cache
    from tg_bot.storage import db

    state = stack_state()
    state["items"] = state["items"][:1]
    state["instance"] = "https://mediahelp-a.invalid"
    monkeypatch.setattr(config, "get_mediahelp_base", lambda: state["instance"])
    cl = await install_external_transports(monkeypatch, state)
    seed_stack_subscription()
    remotes = {}
    reads = []

    async def listing(*, strict=False):
        assert strict
        reads.append(state["instance"])
        return copy.deepcopy(list(state["remote"].values()))

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    try:
        first = await run_backfill_next_page(chat_id=1, list_key="movie_hot")
        assert first["created_ok"] == 1
        # Model an item originally handled by ordinary polling; explicit backfill
        # history deliberately keeps its existing no-catch-up semantics.
        with sqlite3.connect(db._db_path()) as conn:
            conn.execute("UPDATE douban_hotlist_seen SET source='poll' WHERE subject_id='101'")
        remotes[state["instance"]] = state["remote"]
        state.update(instance="https://mediahelp-b.invalid", remote={})
        from douban_hotlist.poller_flow import run_process_one_list
        from douban_hotlist.utils import canonical_list_url

        await run_process_one_list(list_key="movie_hot", list_url=canonical_list_url("movie_hot"))
        assert len(state["posts"]) == 2, "seen 条目的候选筛选也必须依据 B 的实例状态"
        second = await run_backfill_next_page(chat_id=1, list_key="movie_hot", explicit_start=0)
        assert second["already_subscribed"] == 1
        assert state["posts"] == [("movie", 1101), ("movie", 1101)]
        assert "https://mediahelp-b.invalid" in reads
        assert len(state["remote"]) == 1
        state.update(instance="https://mediahelp-a.invalid", remote=remotes["https://mediahelp-a.invalid"])
        third = await run_backfill_next_page(chat_id=1, list_key="movie_hot", explicit_start=0)
        assert third["already_subscribed"] == 1
        assert len(state["posts"]) == 2
        assert store.get_auto_state_bulk(list_key="movie_hot", subject_ids=["101"])["101::movie"]["last_ok"] is True
    finally:
        await cl.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("changed_resolution, original_present", [("unmatched", True), ("wrong_identity", True), ("wrong_identity", False)])
async def test_twelfth_hotlist_post_reconciles_after_response_loss_and_restart(real_stack, monkeypatch, changed_resolution, original_present):
    import httpx

    from douban_hotlist import poll_auto_create, store
    from douban_hotlist.backfill_flow import run_backfill_next_page
    from douban_hotlist.poller_flow import run_process_one_list
    from douban_hotlist.utils import canonical_list_url
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import sub_cache
    from forward_bridge.subscription_state_repo import SubscriptionStateRepo
    from tg_bot.storage import db, schema

    state = stack_state()
    state["items"] = state["items"][:1]
    cl = await install_external_transports(monkeypatch, state)
    seed_stack_subscription()
    attempts, reads, resolved_again, looked_up = [], [], [], []
    refresh = SubscriptionStateRepo.refresh_remote_entry

    async def refresh_original(self, tmdb_id, media_type=""):
        looked_up.append((media_type, tmdb_id))
        return await refresh(self, tmdb_id, media_type)

    monkeypatch.setattr(SubscriptionStateRepo, "refresh_remote_entry", refresh_original)

    async def post(method, url, **kwargs):
        attempts.append(method)
        assert method == "POST" and "create" in url
        if len(attempts) < 12:
            return 200, {"code": 400, "message": "configuration rejected"}, "", "rejected"
        body = kwargs["json"]
        state["remote"][("movie", 1101)] = {"uuid": "movie-1101", "params": copy.deepcopy(body)}
        raise httpx.ReadTimeout("response lost after remote commit")

    async def listing(*, strict=False):
        reads.append(strict)
        return copy.deepcopy(list(state["remote"].values()))

    async def execute(_uuid):
        pytest.fail("只读核对不得 execute")

    monkeypatch.setattr(gateway, "mh_request_json", post)
    monkeypatch.setattr(gateway, "mh_execute_subscription", execute)
    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    try:
        for _ in range(12):
            result = await run_backfill_next_page(chat_id=1, list_key="movie_hot", explicit_start=0)
            assert result["created_fail"] == 1
        assert stack_pending()["101"]["create_attempts"] == 12
        permit = stack_pending()["101"]["permit"]
        assert permit["target_version"] == 1 and permit["tmdb_id"] == 1101 and permit["media_type"] == "movie"
        assert permit["selected_seasons"] == [] and permit["season"] is None
        from forward_bridge.mediahelp_instance import mediahelp_instance_key

        assert permit["instance_key"] == mediahelp_instance_key()
        reads.clear()
        looked_up.clear()
        if not original_present:
            state["remote"] = {("movie", 9999): {"uuid": "wrong-movie", "params": {"tmdb_id": 9999, "media_type": "movie"}}}
        db.close_db()
        db._DB_INITIALIZED = False
        db._DB_INITIALIZED_FOR = ""
        schema.init_db()
        sub_cache.SUB_CACHE.clear()
        state.update(wall=100000.0, mono=100000.0, items=[])

        async def changed_resolver(*_args, **_kwargs):
            resolved_again.append(True)
            if changed_resolution == "unmatched":
                return False, "no_tmdb"
            from forward_bridge.models import ForwardSubscribePayload
            from forward_bridge.subscription_workflow import build_default_subscription_workflow

            return await build_default_subscription_workflow().ensure_subscription(ForwardSubscribePayload(tmdbid="9999", name="Wrong target", type="movie"))

        monkeypatch.setattr(poll_auto_create, "resolve_and_subscribe", changed_resolver)

        async def no_metadata(*_args, **_kwargs):
            pytest.fail("已有发送目标的只读对账不得重新查询豆瓣或 TMDB")

        from douban_hotlist import pending_flow

        monkeypatch.setattr(pending_flow, "evaluate_item", no_metadata)
        await run_process_one_list(list_key="movie_hot", list_url=canonical_list_url("movie_hot"))
        assert reads, "耗尽创建预算后仍必须从持久待办严格核对远端"
        assert looked_up == [("movie", 1101)] and resolved_again == []
        if original_present:
            assert stack_pending() == {}
        else:
            assert stack_pending()["101"]["next_retry_ts"] > state["wall"]
        assert attempts == ["POST"] * 12
        assert store.get_auto_state_bulk(list_key="movie_hot", subject_ids=["101"])["101::movie"]["last_ok"] is original_present
    finally:
        await cl.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("second_case", ["valid", "missing_uuid", "malformed_seasons", "execute_pending", "params_mismatch", "params_match_second"])
async def test_read_only_reconciliation_checks_each_uuid_original_seasons(real_stack, monkeypatch, second_case):
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import sub_cache, sub_ops, subscription_receipts
    from forward_bridge.models import ForwardSubscribePayload
    from forward_bridge.subscription_mutation import observe_subscription_mutations
    from forward_bridge.subscription_workflow import build_default_subscription_workflow

    first = {"uuid": "tv-42-s1", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
    second = {"uuid": "tv-42-s2", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [2]}}
    if second_case == "missing_uuid":
        second.pop("uuid")
    elif second_case == "malformed_seasons":
        second["params"]["selected_seasons"] = ["bad"]
    elif second_case in {"execute_pending", "params_mismatch", "params_match_second"}:
        params = copy.deepcopy(second["params"])
        if second_case == "params_mismatch":
            params["extra"] = "unreconciled"
        subscription_receipts.confirm_subscription("tv", 42, "tv-42-s2", [2], params=params, execute_pending=second_case == "execute_pending")

    async def listing(*, strict=False):
        assert strict
        return [copy.deepcopy(first), copy.deepcopy(second)]

    async def write(*_args, **_kwargs):
        pytest.fail("多 UUID 只读核对不得 POST、PUT 或 execute")

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    monkeypatch.setattr(gateway, "mh_request_json", write)
    monkeypatch.setattr(gateway, "mh_execute_subscription", write)
    monkeypatch.setattr(sub_ops, "mh_request_json", write)
    with observe_subscription_mutations(lambda *_args: pytest.fail("对账不得授权写入"), read_only=True):
        ok, _reason = await build_default_subscription_workflow().ensure_subscription(
            ForwardSubscribePayload(tmdbid="42", name="Demo Show", type="tv", season=2)
        )
    assert ok is (second_case in {"valid", "params_match_second"}), "必须逐个 UUID 核对原始选季，并保留执行与参数屏障"


def _remote_season_record(remote_case):
    record = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [2]}}
    if remote_case == "id_in_subscription_info":
        record["subscription_info"] = {"tmdb_id": str(record["params"].pop("tmdb_id"))}
    elif remote_case == "id_at_top_level":
        record["tmdb_id"] = record["params"].pop("tmdb_id")
    elif remote_case == "fractional_id":
        record["params"]["tmdb_id"] = 42.5
    elif remote_case == "missing_uuid":
        record.pop("uuid")
    elif remote_case == "wrong_type":
        record["params"]["media_type"] = "movie"
    elif remote_case == "missing_seasons":
        record["params"].pop("selected_seasons")
    elif remote_case == "wrong_season":
        record["params"]["selected_seasons"] = [1]
    elif remote_case == "malformed_seasons":
        record["params"]["selected_seasons"] = ["garbage"]
    return record


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "remote_case",
    [
        "valid",
        "id_in_subscription_info",
        "id_at_top_level",
        "fractional_id",
        "empty",
        "error",
        "missing_uuid",
        "wrong_type",
        "missing_seasons",
        "wrong_season",
        "malformed_seasons",
        "receipt_only",
        "execute_pending",
    ],
)
async def test_exhausted_hotlist_reconciliation_requires_complete_remote_evidence(real_stack, monkeypatch, remote_case):
    import httpx

    from douban_hotlist import pending_store, store
    from douban_hotlist.models import HotlistItem
    from douban_hotlist.pending_flow import consume_due, consume_pending
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import sub_cache, sub_ops, subscription_receipts
    from forward_bridge.mediahelp_instance import mediahelp_instance_key

    clock, reads = [1000.0], []
    monkeypatch.setattr(pending_store, "_now", lambda: clock[0])
    seed_stack_subscription(rules={"media": "tv"})
    item = HotlistItem("42", "Demo Show", "", year=2026, media_type="tv")
    pending_store.put_pending(chat_id=1, list_key="movie_hot", item=item, source="poll")
    pending_store.update_pending(
        chat_id=1,
        list_key="movie_hot",
        subject_id="42",
        patch={
            "create_attempts": 12,
            "reason": "create_budget_exhausted",
            "next_retry_ts": None,
            "permit": {
                "target_version": 1,
                "instance_key": mediahelp_instance_key(),
                "media_type": "tv",
                "tmdb_id": 42,
                "selected_seasons": [2],
                "season": 2,
            },
        },
    )
    sub = store.get_subscription(chat_id=1, list_key="movie_hot")
    record = _remote_season_record(remote_case)
    subscription_receipts.begin_create("tv", 42)
    if remote_case in {"receipt_only", "execute_pending"}:
        subscription_receipts.confirm_subscription("tv", 42, "tv-42", [2], execute_pending=remote_case == "execute_pending")

    async def listing(*, strict=False):
        assert strict
        reads.append(clock[0])
        if remote_case == "error":
            raise httpx.ReadTimeout("remote unavailable")
        return [] if remote_case in {"empty", "receipt_only"} else [copy.deepcopy(record)]

    async def write(*_args, **_kwargs):
        pytest.fail("预算耗尽后的对账禁止 POST、PUT 和 execute")

    async def resolve(_sid, **_kwargs):
        pytest.fail("已有许可目标的对账不得重新调用 resolver")

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    monkeypatch.setattr(gateway, "mh_request_json", write)
    monkeypatch.setattr(gateway, "mh_execute_subscription", write)
    monkeypatch.setattr(sub_ops, "mh_request_json", write)
    result = await consume_pending(chat_id=1, list_key="movie_hot", subject_id="42", generation=sub["generation"], resolver=resolve, respect_retry=True)
    assert reads == [1000.0], "旧 next_retry_ts=None 的真实耗尽待办也必须获准只读核对"
    if remote_case in {"valid", "id_in_subscription_info", "id_at_top_level"}:
        assert result["category"] == "already_subscribed"
        assert stack_pending() == {}
    else:
        assert result["category"] == "metadata_pending"
        row = stack_pending()["42"]
        assert row["create_attempts"] == 12
        assert row["next_retry_ts"] > clock[0]
        assert pending_store.list_due_pending(chat_id=1, list_key="movie_hot") == []
        clock[0] = row["next_retry_ts"]
        await consume_due(chat_id=1, list_key="movie_hot", resolver=resolve)
        assert len(reads) == 2
        assert stack_pending()["42"]["create_attempts"] == 12


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "media_type,remote_id,remote_seasons,confirmed",
    [("movie", 42, [], True), ("movie", 43, [], False), ("tv", 42, [], True), ("tv", 42, [2], False)],
)
async def test_legacy_create_reconciles_current_subscription_coverage(real_stack, monkeypatch, media_type, remote_id, remote_seasons, confirmed):
    from douban_hotlist import pending_store, store
    from douban_hotlist.models import HotlistItem
    from douban_hotlist.pending_flow import consume_due
    from forward_bridge import config, sub_cache, sub_ops
    from forward_bridge import mediahelp_subscription_gateway as gateway

    monkeypatch.setattr(config, "get_mediahelp_base", lambda: "https://current.invalid")
    seed_stack_subscription(rules={"media": media_type})
    pending_store.put_pending(chat_id=1, list_key="movie_hot", item=HotlistItem("42", "Original", "", year=2026, media_type=media_type), source="poll")
    permit = {"action": "create", "media_type": media_type, "tmdb_id": 42, "ts": 950.0, "rules_version": 0}
    pending_store.update_pending(
        chat_id=1,
        list_key="movie_hot",
        subject_id="42",
        patch={"create_attempts": 12, "reason": "create_budget_exhausted", "next_retry_ts": None, "permit": permit},
    )
    reads = []

    async def listing(*, strict=False):
        reads.append(strict)
        return [{"uuid": "remote-uuid", "params": {"tmdb_id": remote_id, "media_type": media_type, "selected_seasons": remote_seasons}}]

    async def unexpected_call(*_args, **_kwargs):
        pytest.fail("旧许可的核对只能读取列表，不得重新匹配、创建、更新或执行")

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    monkeypatch.setattr(gateway, "mh_request_json", unexpected_call)
    monkeypatch.setattr(gateway, "mh_execute_subscription", unexpected_call)
    monkeypatch.setattr(sub_ops, "mh_request_json", unexpected_call)
    result = await consume_due(chat_id=1, list_key="movie_hot", resolver=unexpected_call)
    assert reads == [True]
    assert result[0]["category"] == ("already_subscribed" if confirmed else "metadata_pending")
    if confirmed:
        assert stack_pending() == {}
        assert store.get_auto_state_bulk(list_key="movie_hot", subject_ids=["42"])[f"42::{media_type}"]["last_ok"] is True
        monkeypatch.setattr(config, "get_mediahelp_base", lambda: "https://other.invalid")
        assert store.get_auto_state_bulk(list_key="movie_hot", subject_ids=["42"])[f"42::{media_type}"]["last_ok"] is False
    else:
        row = stack_pending()["42"]
        assert row["permit"] == permit and row["create_attempts"] == 12
        assert pending_store.list_due_pending(chat_id=1, list_key="movie_hot") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("permit_fields", [{}, {"action": "update_seasons"}, {"action": "create", "instance_key": "other"}])
async def test_exhausted_legacy_pending_without_complete_target_keeps_safe_backoff(real_stack, monkeypatch, permit_fields):
    from douban_hotlist import pending_store, store
    from douban_hotlist.models import HotlistItem
    from douban_hotlist.pending_flow import consume_due
    from forward_bridge import sub_cache

    clock = [1000.0]
    monkeypatch.setattr(pending_store, "_now", lambda: clock[0])
    seed_stack_subscription()
    pending_store.put_pending(chat_id=1, list_key="movie_hot", item=HotlistItem("42", "Original", "", media_type="movie"), source="poll")
    pending_store.update_pending(
        chat_id=1,
        list_key="movie_hot",
        subject_id="42",
        patch={
            "create_attempts": 12,
            "reason": "create_budget_exhausted",
            "next_retry_ts": None,
            "permit": {"media_type": "movie", "tmdb_id": 42, **permit_fields},
        },
    )

    async def changed_resolver(*_args, **_kwargs):
        pytest.fail("不完整旧许可不能用重新匹配目标冒充历史目标")

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", changed_resolver)
    result = await consume_due(chat_id=1, list_key="movie_hot", resolver=changed_resolver)
    assert result[0]["category"] == "metadata_pending" and result[0]["reason"] == "create_budget_exhausted"
    row = stack_pending()["42"]
    assert row["create_attempts"] == 12 and row["next_retry_ts"] > clock[0]
    assert pending_store.list_due_pending(chat_id=1, list_key="movie_hot") == []
    assert not store.get_auto_state_bulk(list_key="movie_hot", subject_ids=["42"])["42::movie"]["last_ok"]


@pytest.mark.asyncio
async def test_twelfth_tv_send_preserves_exact_season_and_reconciles_second_uuid(real_stack, monkeypatch):
    import httpx

    from douban_hotlist import pending_flow, pending_store, store
    from douban_hotlist.models import HotlistItem
    from forward_bridge import mediahelp_subscription_gateway as gateway
    from forward_bridge import subscription_workflow
    from forward_bridge.mediahelp_instance import mediahelp_instance_key
    from forward_bridge.models import ForwardSubscribePayload

    state = stack_state()
    cl = await install_external_transports(monkeypatch, state)
    monkeypatch.setattr(subscription_workflow, "get_enable_season_filter", lambda: True)
    seed_stack_subscription(rules={"media": "tv"})
    pending_store.put_pending(chat_id=1, list_key="movie_hot", item=HotlistItem("42", "Demo Show", "", year=2026, media_type="tv"), source="poll")
    sub = store.get_subscription(chat_id=1, list_key="movie_hot")
    bodies = []

    async def send(method, _url, **kwargs):
        assert method == "POST"
        bodies.append(copy.deepcopy(kwargs["json"]))
        if len(bodies) < 12:
            return 200, {"code": 400, "message": "configuration rejected"}, "", "rejected"
        state["remote"] = {
            ("tv", 1): {"uuid": "tv-42-s1", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}},
            ("tv", 2): {"uuid": "tv-42-s2", "params": copy.deepcopy(kwargs["json"])},
        }
        raise httpx.ReadTimeout("remote committed season two")

    async def resolve(*_args, **_kwargs):
        return await subscription_workflow.build_default_subscription_workflow().ensure_subscription(
            ForwardSubscribePayload(tmdbid="42", name="Demo Show", type="tv", season=2)
        )

    async def no_resolve(*_args, **_kwargs):
        pytest.fail("耗尽后不能重新读取元数据或解析目标")

    monkeypatch.setattr(gateway, "mh_request_json", send)
    try:
        for _ in range(12):
            result = await pending_flow.consume_pending(chat_id=1, list_key="movie_hot", subject_id="42", generation=sub["generation"], resolver=resolve)
            assert result["category"] == "created_fail"
        permit = stack_pending()["42"]["permit"]
        assert all(body["selected_seasons"] == [2] for body in bodies)
        assert permit["selected_seasons"] == [2] and permit["season"] == 2
        assert permit["tmdb_id"] == 42 and permit["media_type"] == "tv" and permit["instance_key"] == mediahelp_instance_key()
        shared = store.get_auto_state_bulk(list_key="movie_hot", subject_ids=["42"])["42::tv"]
        assert json.loads(shared["last_reason"])["instances"][mediahelp_instance_key()]["permit"] == permit
        state["wall"] = 100000.0
        monkeypatch.setattr(pending_flow, "evaluate_item", no_resolve)
        result = await pending_flow.consume_due(chat_id=1, list_key="movie_hot", resolver=no_resolve)
        assert result[0]["category"] == "already_subscribed" and stack_pending() == {}
        assert len(bodies) == 12
    finally:
        await cl.aclose()
