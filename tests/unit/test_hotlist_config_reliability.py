from __future__ import annotations

import asyncio
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException

from douban_hotlist import default_rules_store, store, store_subscription_ops
from services.hotlist.usecases import HotlistUsecase


@pytest.fixture
def config_db(tmp_path, monkeypatch):
    path = tmp_path / "hotlist.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE douban_hotlist_subscription (chat_id INTEGER, list_key TEXT, list_url TEXT, mode TEXT, "
            "filters_json TEXT, created_ts REAL, updated_ts REAL, PRIMARY KEY(chat_id,list_key))"
        )
    statements = []

    def run(work, *, retries=2):
        del retries
        with sqlite3.connect(path, timeout=5) as connection:
            connection.set_trace_callback(statements.append)
            return work(connection)

    monkeypatch.setattr(store_subscription_ops, "init_db", lambda: None)
    monkeypatch.setattr(store_subscription_ops._db, "_with_retry", run)
    store.upsert_subscription(chat_id=1, list_key="movie", filters={"auto_rules": {"year_min": 2020}})
    return path, statements


def test_filter_patch_cas_rejects_stale_editor_and_preserves_first_change(config_db):
    assert store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"auto_rules": {"min_rating": 9}}, expected_version=0) == 1
    with pytest.raises(store.SubscriptionConflictError):
        store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"auto_rules": {"year_min": 2021}}, expected_version=0)
    sub = store.get_subscription(chat_id=1, list_key="movie")
    assert sub["filters"]["auto_rules"] == {"min_rating": 9.0}
    assert sub["rules_version"] == 1


def test_filter_patch_takes_write_lock_before_read_and_cas_has_one_winner(config_db):
    _, statements = config_db
    statements.clear()

    def update(rating):
        try:
            return store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"auto_rules": {"min_rating": rating}}, expected_version=0)
        except store.SubscriptionConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(update, (8, 9)), key=str) == [1, "conflict"]
    assert next(sql for sql in statements if sql.startswith(("BEGIN", "SELECT"))) == "BEGIN IMMEDIATE"


def test_user_patch_replaces_rules_atomically_without_touching_system_state(config_db):
    store.patch_subscription_system_filters(chat_id=1, list_key="movie", patch={"baseline_ready": True, "backfill_cursor": 40})

    def pending(connection, filters):
        assert connection.in_transaction
        filters["_hotlist_state"]["pending"] = {"42": {"status": "retry"}}
        return "persisted"

    assert store.mutate_subscription_filters(chat_id=1, list_key="movie", mutator=pending) == "persisted"
    assert (
        store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"auto_rules": {"min_rating": 8}, "notify_new_items": False}, expected_version=0)
        == 1
    )
    sub = store.get_subscription(chat_id=1, list_key="movie")
    assert sub["filters"]["_hotlist_state"]["pending"] == {"42": {"status": "retry"}}
    assert sub["filters"]["backfill_cursor"] == 40
    assert sub["filters"]["auto_rules"] == {"min_rating": 8.0}


def test_create_initializes_system_state_atomically_without_overwriting_existing(config_db):
    assert store.create_subscription(chat_id=2, list_key="movie", filters={"auto_rules": {"year_min": 2020}}, system_filters={"baseline_ready": False})
    first = store.get_subscription(chat_id=2, list_key="movie")
    assert first["filters"]["baseline_ready"] is False
    assert not store.create_subscription(chat_id=2, list_key="movie", filters={}, system_filters={"baseline_ready": True})
    assert store.get_subscription(chat_id=2, list_key="movie") == first


@pytest.mark.parametrize("patch", [{"_hotlist_state": {}}, {"baseline_ready": True}, {"backfill_cursor": 0}])
def test_user_patch_rejects_system_fields(config_db, patch):
    with pytest.raises(ValueError):
        store.patch_subscription_filters(chat_id=1, list_key="movie", patch=patch)


@pytest.mark.asyncio
async def test_public_subscription_returns_read_only_backfill_cursor(config_db):
    from services.hotlist.usecases import HotlistUsecase

    store.patch_subscription_system_filters(chat_id=1, list_key="movie", patch={"backfill_cursor": 40})
    [item] = (await HotlistUsecase().list_subscriptions(1))["items"]
    assert item.get("backfill_cursor") == 40
    assert "backfill_cursor" not in item["filters"]


def test_legacy_default_region_allows_edit_and_copy(config_db, tmp_path, monkeypatch):
    path = tmp_path / "default.json"
    path.write_text('{"min_rating":7,"region":"jp"}', encoding="utf-8")
    monkeypatch.setattr(default_rules_store, "_default_path", lambda: path)
    rules = default_rules_store.load_default_rules()
    assert json.loads(path.read_text())["region"] == "jp"
    assert store.create_subscription(chat_id=2, list_key="movie", filters={"auto_rules": rules})
    assert default_rules_store.save_default_rules({**rules, "min_rating": 9}) == {"min_rating": 9}


@pytest.mark.asyncio
async def test_first_telegram_preview_shows_last_snapshot_during_cooldown(monkeypatch):
    from unittest.mock import AsyncMock

    from douban_hotlist.models import HotlistItem
    from tg_bot.features.hotlist import ui_pages

    snapshot = {"list_title": "旧榜单", "last_items": [HotlistItem("42", "Cached Film", "").to_dict()]}
    monkeypatch.setattr(ui_pages, "get_snapshot", lambda _key: snapshot)
    monkeypatch.setattr(ui_pages, "get_subscription", lambda **kw: None)
    monkeypatch.setattr(ui_pages, "count_ignores", lambda **kw: 0)
    monkeypatch.setattr(ui_pages, "fetch_text", AsyncMock(side_effect=RuntimeError("cooldown")))
    monkeypatch.setattr(ui_pages, "_build_keyboard", lambda **kw: [])
    sender = AsyncMock()
    monkeypatch.setattr(ui_pages, "tg_edit_message_kb", sender)
    await ui_pages._render_hotlist_panel_in_message(
        chat_id=1, user_id=1, chat_type="private", list_key="movie", list_url="https://example.invalid/", message_id=1, token="fixture"
    )
    text = sender.await_args.args[2]
    assert "Cached Film" in text and "快照" in text


def test_upsert_preserves_internal_state_when_clearing_user_filters(config_db):
    store.patch_subscription_system_filters(chat_id=1, list_key="movie", patch={"baseline_ready": True})
    before = store.get_subscription(chat_id=1, list_key="movie")
    store.upsert_subscription(chat_id=1, list_key="movie", filters=None)
    assert store.get_subscription(chat_id=1, list_key="movie")["filters"] == before["filters"]
    store.upsert_subscription(chat_id=1, list_key="movie", filters={})
    after = store.get_subscription(chat_id=1, list_key="movie")
    assert "auto_rules" not in after["filters"]
    assert after["filters"]["baseline_ready"] is True
    assert after["generation"] == before["generation"]
    assert after["rules_version"] == 1


def test_deleted_subscription_is_not_found_and_recreate_rejects_old_generation(config_db):
    path, _ = config_db
    old = store.get_subscription(chat_id=1, list_key="movie")
    with sqlite3.connect(path) as connection:
        connection.execute("DELETE FROM douban_hotlist_subscription")
    with pytest.raises(store.SubscriptionNotFoundError):
        store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"auto_rules": {}}, expected_version=0)
    store.upsert_subscription(chat_id=1, list_key="movie")
    with pytest.raises(store.SubscriptionConflictError):
        store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"auto_rules": {}}, expected_version=0, expected_generation=old["generation"])


def test_legacy_subscription_generation_is_consistent_across_readers(config_db):
    path, _ = config_db
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE douban_hotlist_subscription SET filters_json=?", ('{"auto_rules":{"year_min":2020}}',))
    direct = store.get_subscription(chat_id=1, list_key="movie")
    assert store.list_subscribers("movie")[0]["generation"] == direct["generation"]
    store.patch_subscription_system_filters(chat_id=1, list_key="movie", patch={"baseline_ready": True}, expected_generation=direct["generation"])
    assert store.get_subscription(chat_id=1, list_key="movie")["generation"] == direct["generation"]


def test_internal_transaction_rolls_back_all_mutations_on_failure(config_db):
    before = store.get_subscription(chat_id=1, list_key="movie")

    def fail(connection, filters):
        filters["_hotlist_state"]["pending"] = {"1": {"reason": "temporary"}}
        connection.execute("UPDATE douban_hotlist_subscription SET mode='unexpected' WHERE chat_id=1")
        raise OSError("disk failure")

    with pytest.raises(OSError, match="disk failure"):
        store.mutate_subscription_filters(chat_id=1, list_key="movie", mutator=fail)
    assert store.get_subscription(chat_id=1, list_key="movie") == before


@pytest.mark.parametrize(
    "rules",
    [
        {"year_min": 2024, "year_max": 2020},
        {"min_rating": -1},
        {"min_rating": 11},
        {"min_rating": float("nan")},
        {"min_rating": float("inf")},
        {"min_rating": True},
        {"media": "person"},
        {"auto_top_n": 0},
        {"auto_top_n": 101},
        {"auto_top_n": 1.5},
        {"auto_top_n": True},
        {"year_min": 2020.5},
        {"kw_white": ["综艺"], "kw_black": ["综艺"]},
        {"unknown": 1},
    ],
)
def test_rules_reject_invalid_inputs_before_normalization(config_db, rules):
    with pytest.raises(ValueError):
        store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"auto_rules": rules}, expected_version=0)
    assert store.get_subscription(chat_id=1, list_key="movie")["filters"]["auto_rules"] == {"year_min": 2020}


def test_clearing_topn_removes_legacy_limit_and_scans_page_size(config_db):
    from douban_hotlist.config_state import effective_scan_count, effective_top_n

    store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"top_n": 10})
    store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"auto_rules": {"auto_top_n": 50}})
    filters = store.get_subscription(chat_id=1, list_key="movie")["filters"]
    assert "top_n" not in filters
    assert effective_top_n(filters) == 50
    assert effective_scan_count(filters) == 50
    store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"auto_rules": {"auto_top_n": None}})
    filters = store.get_subscription(chat_id=1, list_key="movie")["filters"]
    assert effective_top_n(filters) is None
    assert effective_scan_count(filters) == 20
    assert effective_scan_count({"page_size": 300}) == 100
    assert effective_top_n({"top_n": 10, "auto_rules": {"auto_top_n": None}}) is None


def test_http_usecase_maps_conflict_not_found_and_validation(config_db):
    usecase = HotlistUsecase()
    for kwargs, code in [
        ({"expected_version": 4, "patch": {"auto_rules": {}}}, 409),
        ({"expected_version": 0, "patch": {"auto_rules": {"min_rating": 11}}}, 400),
    ]:
        with pytest.raises(HTTPException) as raised:
            asyncio.run(usecase.patch_subscription(chat_id=1, list_key="movie", **kwargs))
        assert raised.value.status_code == code
    with pytest.raises(HTTPException) as raised:
        asyncio.run(usecase.patch_subscription(chat_id=1, list_key="missing", patch={}, expected_version=0))
    assert raised.value.status_code == 404


def test_public_subscription_list_excludes_internal_state(config_db):
    result = asyncio.run(HotlistUsecase().list_subscriptions(1))
    assert "_hotlist_state" not in json.dumps(result)
    assert result["items"][0]["rules_version"] == 0


def test_default_template_write_failure_is_not_success(tmp_path, monkeypatch):
    monkeypatch.setattr(default_rules_store, "_default_path", lambda: tmp_path / "new" / "rules.json")
    monkeypatch.setattr(default_rules_store, "save_json", lambda *_args: False)
    with pytest.raises(OSError):
        default_rules_store.save_default_rules({"year_min": 2020})


def test_default_template_validates_before_write(monkeypatch):
    writes = []
    monkeypatch.setattr(default_rules_store, "save_json", lambda *args: writes.append(args))
    with pytest.raises(ValueError):
        default_rules_store.save_default_rules({"auto_top_n": 0})
    assert not writes


def test_default_template_reads_legacy_without_migration_and_saves_new_path(tmp_path, monkeypatch):
    new_path, legacy = tmp_path / "new" / "rules.json", tmp_path / "old.json"
    legacy.write_text('{"year_min":2020}', encoding="utf-8")
    calls = []

    def resolve(path, *, fallback_name):
        calls.append((path, fallback_name))
        return new_path, True

    monkeypatch.setattr(default_rules_store, "resolve_file_with_data_fallback", resolve)
    monkeypatch.setattr(default_rules_store, "_LEGACY_PATH", legacy)
    assert default_rules_store.load_default_rules() == {"year_min": 2020}
    assert not new_path.exists()
    assert calls == [("/data/hotlist/default_rules.json", "hotlist/default_rules.json")]
    default_rules_store.save_default_rules({"year_min": 2021})
    assert json.loads(new_path.read_text()) == {"year_min": 2021}
    assert json.loads(legacy.read_text()) == {"year_min": 2020}


@pytest.mark.asyncio
async def test_tg_rule_preserves_full_rules_uses_cas_and_reports_invalid_input(config_db, monkeypatch):
    from tg_bot.features.hotlist import commands

    sent = []

    async def send(_chat_id, text):
        sent.append(text)

    monkeypatch.setattr(commands, "_owner_chat_id", lambda chat_id: chat_id)
    monkeypatch.setattr(commands, "tg_send_message", send)
    await commands.handle_cmd_hotlist_rule(1, 1, "private", "movie auto_top_n=50")
    sub = store.get_subscription(chat_id=1, list_key="movie")
    assert sub["filters"]["auto_rules"]["year_min"] == 2020
    assert sub["filters"]["auto_rules"]["auto_top_n"] == 50
    assert sub["rules_version"] == 1
    for args in ("auto_top_n=0", "rating=nonsense", "media=person", "unrecognized=1"):
        await commands.handle_cmd_hotlist_rule(1, 1, "private", f"movie {args}")
        assert "失败" in sent[-1] or "无效" in sent[-1]
        assert store.get_subscription(chat_id=1, list_key="movie")["rules_version"] == 1


@pytest.mark.asyncio
async def test_tg_rule_race_is_reported_without_overwriting_new_rules(config_db, monkeypatch):
    from tg_bot.features.hotlist import commands

    original = commands.get_subscription
    sent = []

    def racing_read(**kwargs):
        sub = original(**kwargs)
        store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"auto_rules": {"year_min": 2022}}, expected_version=0)
        return sub

    async def send(_chat_id, text):
        sent.append(text)

    monkeypatch.setattr(commands, "get_subscription", racing_read)
    monkeypatch.setattr(commands, "_owner_chat_id", lambda chat_id: chat_id)
    monkeypatch.setattr(commands, "tg_send_message", send)
    await commands.handle_cmd_hotlist_rule(1, 1, "private", "movie min_rating=8")
    assert "刷新" in sent[-1]
    assert store.get_subscription(chat_id=1, list_key="movie")["filters"]["auto_rules"] == {"year_min": 2022}


@pytest.mark.asyncio
async def test_http_patch_missing_version_returns_409_and_old_editor_conflicts(config_db):
    from starlette.requests import Request

    from admin.routes_hotlist import admin_hotlist_patch

    async def request_for(body):
        async def receive():
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}

        return Request({"type": "http", "method": "POST", "path": "/admin/api/hotlist/patch", "headers": []}, receive)

    body = {"chat_id": 1, "list_key": "movie", "patch": {"auto_rules": {"min_rating": 8}}}
    with pytest.raises(HTTPException) as raised:
        await admin_hotlist_patch(await request_for(body), user="admin")
    assert raised.value.status_code == 409

    body["expected_version"] = 0
    assert (await admin_hotlist_patch(await request_for(body), user="admin"))["rules_version"] == 1
    with pytest.raises(HTTPException) as raised:
        await admin_hotlist_patch(await request_for(body), user="admin")
    assert raised.value.status_code == 409


def test_user_patch_does_not_accept_new_nonfunctional_region_rule(config_db):
    with pytest.raises(ValueError, match="region"):
        store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"auto_rules": {"region": "中国"}})


@pytest.mark.asyncio
async def test_default_template_http_invalid_type_is_rejected(config_db, tmp_path, monkeypatch):
    from starlette.requests import Request

    from admin.routes_hotlist import admin_hotlist_default_rules_save

    monkeypatch.setattr(default_rules_store, "_default_path", lambda: tmp_path / "rules.json")

    async def receive():
        return {"type": "http.request", "body": b'{"rules": []}', "more_body": False}

    request = Request({"type": "http", "method": "PUT", "path": "/admin/api/hotlist/default-rules", "headers": []}, receive)
    with pytest.raises(HTTPException) as raised:
        await admin_hotlist_default_rules_save(request, user="admin")
    assert raised.value.status_code == 400
    assert not (tmp_path / "rules.json").exists()


@pytest.mark.asyncio
async def test_default_template_http_storage_failure_returns_500(tmp_path, monkeypatch):
    from starlette.requests import Request

    from admin.routes_hotlist import admin_hotlist_default_rules_save

    monkeypatch.setattr(default_rules_store, "_default_path", lambda: tmp_path / "rules.json")
    monkeypatch.setattr(default_rules_store, "save_json", lambda *_args: False)

    async def receive():
        return {"type": "http.request", "body": b'{"rules":{"year_min":2020}}', "more_body": False}

    request = Request({"type": "http", "method": "PUT", "path": "/admin/api/hotlist/default-rules", "headers": []}, receive)
    with pytest.raises(HTTPException) as raised:
        await admin_hotlist_default_rules_save(request, user="admin")
    assert raised.value.status_code == 500


@pytest.mark.asyncio
async def test_tg_button_editor_rejects_concurrent_rule_update(config_db, monkeypatch):
    from tg_bot.features.hotlist import ui_router_flow as flow

    answers = []

    async def answer(_callback_id, text):
        answers.append(text)

    async def render(*_args, **_kwargs):
        return None

    monkeypatch.setattr(flow, "tg_answer_callback", answer)
    monkeypatch.setattr(flow, "_render_rules_editor", render)
    view = flow.HotlistViewState(owner_id=1, chat_type="private", list_key="movie", list_url="", panel_back_token=None, token="", view="rules")
    ctx = flow.HotlistCallbackContext(cb_id="cb", chat_id=1, user_id=1, message_id=0, token="", action=flow.HotlistAction("rset"), view="rules")
    rules = flow._load_rules(view)
    store.patch_subscription_filters(chat_id=1, list_key="movie", patch={"auto_rules": {"year_min": 2022}}, expected_version=0)
    rules["min_rating"] = 8
    await flow._persist_rules_update(ctx, view, rules=rules, notice="已更新")
    assert any("刷新" in text for text in answers)
    assert store.get_subscription(chat_id=1, list_key="movie")["filters"]["auto_rules"] == {"year_min": 2022}
