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
