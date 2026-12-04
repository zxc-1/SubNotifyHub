"""热榜订阅：暂停真正生效、网页新建订阅首轮只追新、重复添加不覆盖进度和规则。

真实临时 SQLite 跑轮询 / 补抓 / 新增用例；只替换外部副作用：豆瓣抓取、resolve_and_subscribe、TG 发送。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import douban_hotlist.backfill_flow as backfill_flow
import douban_hotlist.builtins as hotlist_builtins
import douban_hotlist.fetcher as hotlist_fetcher
import douban_hotlist.poll_auto_create as poll_auto_create
import douban_hotlist.poll_fetch as poll_fetch
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from douban_hotlist import store as hotlist_store
from douban_hotlist.poller_flow import run_process_one_list
from douban_hotlist.utils import canonical_list_url
from settings.runtime import reload_settings, set_settings
from tg_bot.storage import db as storage_db
from tg_bot.storage import schema

LIST_KEY = "movie_real_time_hotest"
CHAT_ID = 4242


class FakeDouban:
    """按 start / count 切片返回 rexxar 形状的 JSON，解析交给真实 parser。"""

    def __init__(self, titles: list[tuple[str, str]]) -> None:
        self.items = list(titles)
        self.calls: list[tuple[int, int]] = []

    async def fetch(self, *, list_key: str, start: int = 0, count: int = 20, list_url: str = "") -> tuple[int, object, str]:
        self.calls.append((int(start), int(count)))
        page = self.items[int(start) : int(start) + int(count)]
        data = {
            "subject_collection": {"name": "实时热门电影"},
            "subject_collection_items": [{"id": sid, "title": title, "url": f"https://movie.douban.com/subject/{sid}/"} for sid, title in page],
        }
        return 200, data, ""


@dataclass
class Externals:
    douban: FakeDouban
    created: list[str] = field(default_factory=list)
    sent: list[str] = field(default_factory=list)


@pytest.fixture
def real_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_path = tmp_path / "hotlist_pause.db"
    monkeypatch.setenv("TG_BOT_DB_PATH", str(db_path))
    set_settings(None)
    reload_settings()
    storage_db.close_db()
    storage_db._DB_INITIALIZED = False
    storage_db._DB_INITIALIZED_FOR = ""
    schema.init_db()
    yield db_path
    storage_db.close_db()
    storage_db._DB_INITIALIZED = False
    storage_db._DB_INITIALIZED_FOR = ""


@pytest.fixture
def ext(real_db: Path, monkeypatch: pytest.MonkeyPatch) -> Externals:
    out = Externals(douban=FakeDouban([("101", "电影101"), ("102", "电影102"), ("103", "电影103")]))
    monkeypatch.setattr(poll_fetch, "fetch_collection_items", out.douban.fetch)
    monkeypatch.setattr(hotlist_fetcher, "_fetch_collection_items", out.douban.fetch)

    async def _resolve_and_subscribe(subject_id: str, **_kwargs: Any) -> tuple[bool, str]:
        from forward_bridge.subscription_mutation import before_subscription_mutation

        before_subscription_mutation("create", "movie", int(subject_id))
        out.created.append(str(subject_id))
        return True, "ok"

    async def _resolve_subject_meta(_subject_id: str, **_kwargs: Any) -> dict[str, Any]:
        return {"imdb_id": "", "year": None, "media_type_hint": "", "tags": []}

    async def _send(chat_id: int, text: str, **_kwargs: Any) -> None:
        out.sent.append(str(text))

    monkeypatch.setattr(poll_auto_create, "resolve_and_subscribe", _resolve_and_subscribe)
    monkeypatch.setattr(backfill_flow, "resolve_and_subscribe", _resolve_and_subscribe)
    monkeypatch.setattr(backfill_flow, "resolve_subject_meta", _resolve_subject_meta)
    from douban_hotlist import resolver

    monkeypatch.setattr(resolver, "resolve_subject_meta", _resolve_subject_meta)
    monkeypatch.setattr(backfill_flow, "tg_send_message", _send)
    return out


def _subscribe(filters: dict[str, Any], *, chat_id: int = CHAT_ID) -> None:
    from douban_hotlist.config_validation import SYSTEM_FIELDS

    user = {key: value for key, value in filters.items() if key not in SYSTEM_FIELDS}
    system = {key: value for key, value in filters.items() if key in SYSTEM_FIELDS}
    hotlist_store.upsert_subscription(chat_id=chat_id, list_key=LIST_KEY, list_url=canonical_list_url(LIST_KEY), filters=user)
    if system:
        hotlist_store.patch_subscription_system_filters(chat_id=chat_id, list_key=LIST_KEY, patch=system)


async def _poll() -> None:
    await run_process_one_list(list_key=LIST_KEY, list_url=canonical_list_url(LIST_KEY))


def _seen(ids: list[str], *, chat_id: int = CHAT_ID) -> set[str]:
    return hotlist_store.get_seen_in(chat_id=chat_id, list_key=LIST_KEY, subject_ids=ids)


def _filters(*, chat_id: int = CHAT_ID) -> dict[str, Any]:
    sub = hotlist_store.get_subscription(chat_id=chat_id, list_key=LIST_KEY) or {}
    return dict(sub.get("filters") or {})


# ---------------------------------------------------------------- 暂停


@pytest.mark.parametrize(
    ("filters", "paused"),
    [
        ({}, False),
        ({"notify_new_items": True}, False),
        ({"notify_new_items": False}, True),
        ({"notify_new_items": "false"}, True),
        ({"notify_new": False}, True),
        ({"notify": False}, True),
        ({"notify_new": False, "notify_new_items": True}, False),
    ],
)
def test_read_paused_follows_notify_new_fallback_chain(filters: dict[str, Any], paused: bool) -> None:
    from douban_hotlist.rules import read_paused

    assert read_paused(filters) is paused


@pytest.mark.asyncio
async def test_paused_poll_creates_nothing_but_still_advances_seen(ext: Externals) -> None:
    _subscribe({"notify_new_items": False})

    await _poll()

    assert ext.created == []
    assert _seen(["101", "102", "103"]) == {"101", "102", "103"}


@pytest.mark.asyncio
async def test_resume_only_processes_items_that_enter_after_resume(ext: Externals) -> None:
    ext.douban.items = [("101", "电影101"), ("102", "电影102")]
    _subscribe({"notify_new_items": False})
    await _poll()
    ext.douban.items.append(("103", "暂停期间上榜"))
    await _poll()
    assert ext.created == []

    hotlist_store.patch_subscription_filters(chat_id=CHAT_ID, list_key=LIST_KEY, patch={"notify_new_items": True})
    await _poll()
    assert ext.created == [], "暂停期间进榜的条目恢复后不应自动建订阅"

    ext.douban.items.append(("104", "恢复后上榜"))
    await _poll()
    assert ext.created == ["104"]


def test_apply_meta_rules_skips_paused_subscriber() -> None:
    from douban_hotlist import poller_flow
    from douban_hotlist.flow_types import HotlistPollContext, HotlistPollState, HotlistSubscriberConfig
    from douban_hotlist.models import HotlistItem

    cfg = HotlistSubscriberConfig(
        chat_id=CHAT_ID,
        mode="incremental",
        notify_new=False,
        notify_auto=True,
        auto_on=True,
        top_n=None,
        page_size=20,
        auto_rules={"media": "movie"},
        baseline_ready=True,
        paused=True,
    )
    item = HotlistItem(subject_id="101", title="电影101", url="https://movie.douban.com/subject/101/", rank=1)
    state = HotlistPollState(
        per_chat={CHAT_ID: {"cfg": cfg, "seen": set(), "unseen_items": [item]}},
        meta_cache={"101": {"year": 2024, "media_type_hint": "movie", "tags": []}},
    )

    poller_flow._apply_meta_rules(
        HotlistPollContext(list_key=LIST_KEY, list_url=canonical_list_url(LIST_KEY)),
        state,
        meta_need_ids={"101"},
        auto_state_map={},
        auto_enabled_global=True,
    )

    assert state.auto_need_keys == set()


def _admin_user(_request: Request) -> str:
    return "admin"


def test_list_endpoint_reports_legacy_pause_flag_as_paused(real_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOTLIST_ENABLED", "false")
    reload_settings()
    hotlist_store.upsert_subscription(chat_id=1, list_key="movie_top250", list_url=canonical_list_url("movie_top250"), filters={"notify_new_items": False})
    hotlist_store.upsert_subscription(chat_id=1, list_key="tv_hot", list_url=canonical_list_url("tv_hot"), filters={"notify_new": False})
    hotlist_store.upsert_subscription(chat_id=1, list_key="movie_hot_gaia", list_url=canonical_list_url("movie_hot_gaia"), filters={"auto_rules": {}})
    monkeypatch.setattr(hotlist_builtins, "get_builtin_lists", lambda: [])
    app = create_app()
    app.dependency_overrides[get_admin_user] = _admin_user
    with TestClient(app) as client:
        resp = client.get("/admin/api/hotlist/list", params={"chat_id": 1})

    assert resp.status_code == 200, resp.text
    payload = resp.json()
    data = payload["data"] if payload.get("success") is True else payload
    paused = {s["list_key"]: s.get("paused") for s in data["subscriptions"]}
    assert paused == {"movie_top250": True, "tv_hot": True, "movie_hot_gaia": False}


@pytest.mark.asyncio
async def test_manual_backfill_still_creates_while_paused(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    _subscribe({"notify_new_items": False})

    result = await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)

    assert sorted(ext.created) == ["101", "102", "103"]
    assert result["created_ok"] == 3
    assert len(ext.sent) == 1


# ---------------------------------------------------------------- 已见但不该补漏：baseline / 手动补抓

# TG 与网页新建订阅写入的首轮状态（tg_bot/features/hotlist/commands.py 同款）
TG_FIRST_ROUND = {"sub_policy": "new_only", "page_size": 20, "baseline_pages": 1, "backfill_cursor": 0, "baseline_ready": False, "baseline_attempts": 0}


@pytest.mark.asyncio
@pytest.mark.parametrize("baseline_via", ["subscribe_task", "first_poll"])
async def test_new_only_baseline_items_are_not_backfilled_by_later_polls(ext: Externals, baseline_via: str) -> None:
    _subscribe(dict(TG_FIRST_ROUND))
    if baseline_via == "subscribe_task":
        await backfill_flow.run_init_baseline_after_subscribe(chat_id=CHAT_ID, list_key=LIST_KEY)
    await _poll()
    await _poll()
    assert ext.created == [], "只追新：订阅时已在榜上的条目不应在之后的轮询里被当成「历史漏订」补建"

    ext.douban.items.append(("104", "订阅后上榜"))
    await _poll()
    assert ext.created == ["104"]


@pytest.mark.asyncio
async def test_poll_does_not_recreate_items_already_handled_by_manual_backfill(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    _subscribe({})
    await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)
    assert sorted(ext.created) == ["101", "102", "103"]

    await _poll()

    assert sorted(ext.created) == ["101", "102", "103"], "手动补抓过的条目不应被下一轮轮询再建一次（重复建会再推一条「已订阅」通知）"


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_source", ["poll", ""])
async def test_seen_but_never_attempted_items_are_still_backfilled(ext: Externals, legacy_source: str) -> None:
    # 真正的历史漏订：轮询记了已见、却没留下任何尝试记录（例如上次轮询中途中断）——这类仍要补建
    _subscribe({})
    hotlist_store.add_seen_many(chat_id=CHAT_ID, list_key=LIST_KEY, subject_ids=["101", "102"], source=legacy_source)

    await _poll()

    assert sorted(ext.created) == ["101", "102", "103"]


@pytest.mark.asyncio
async def test_pause_only_affects_the_paused_subscriber(ext: Externals) -> None:
    other_chat = CHAT_ID + 1
    _subscribe({"notify_new_items": False})
    _subscribe({}, chat_id=other_chat)
    await _poll()
    created_before_resume = sorted(ext.created)

    hotlist_store.patch_subscription_filters(chat_id=CHAT_ID, list_key=LIST_KEY, patch={"notify_new_items": True})
    await _poll()

    assert created_before_resume == ["101", "102", "103"], "另一个订阅不受暂停影响，照常建"
    assert sorted(ext.created) == ["101", "102", "103"], "恢复后不重复建：这些条目已由另一个订阅尝试过（尝试记录按榜单+条目共享）"


# ---------------------------------------------------------------- 手动补抓 / TG「包含当前」失败的条目：交给轮询按退避重试


def _failing_resolver(monkeypatch: pytest.MonkeyPatch, ext: Externals, fail: set[str]) -> list[str]:
    """fail 里的条目返回可重试的失败原因；其余照常建。返回每次尝试的 subject_id。"""
    attempts: list[str] = []

    async def _resolve(subject_id: str, **_kwargs: Any) -> tuple[bool, str]:
        attempts.append(str(subject_id))
        if str(subject_id) in fail:
            return False, "exception:MediaHelp timeout"
        from forward_bridge.subscription_mutation import before_subscription_mutation

        before_subscription_mutation("create", "movie", int(subject_id))
        ext.created.append(str(subject_id))
        return True, "ok"

    monkeypatch.setattr(poll_auto_create, "resolve_and_subscribe", _resolve)
    monkeypatch.setattr(backfill_flow, "resolve_and_subscribe", _resolve)
    return attempts


def _make_retry_due(subject_id: str) -> None:
    from douban_hotlist.pending_store import update_pending

    update_pending(chat_id=CHAT_ID, list_key=LIST_KEY, subject_id=subject_id, patch={"next_retry_ts": 1})


@pytest.mark.asyncio
async def test_manual_backfill_failures_are_retried_by_polls_once_due(ext: Externals, monkeypatch: pytest.MonkeyPatch) -> None:
    from services.hotlist.usecases import HotlistUsecase

    fail = {"102"}
    attempts = _failing_resolver(monkeypatch, ext, fail)
    _subscribe({})
    await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)
    assert sorted(ext.created) == ["101", "103"]

    await _poll()
    assert attempts.count("102") == 1, "退避时间没到，不立刻重试"

    fail.clear()
    _make_retry_due("102")
    await _poll()

    assert attempts.count("102") == 2, "补抓失败的条目要交给轮询按退避重试（原来靠误补漏碰巧重试）"
    assert sorted(ext.created) == ["101", "102", "103"], "补抓成功的条目不会被轮询再建一次"
    states = hotlist_store.get_auto_state_bulk(list_key=LIST_KEY, subject_ids=["101", "102", "103"])
    assert {key.split("::")[0] for key in states} == {"101", "102", "103"}, "补抓尝试过的条目都留下尝试记录"
    assert all(s.get("last_ok") for s in states.values())


@pytest.mark.asyncio
async def test_tg_include_current_failures_are_retried_by_polls_once_due(ext: Externals, monkeypatch: pytest.MonkeyPatch) -> None:
    fail = {"101"}
    attempts = _failing_resolver(monkeypatch, ext, fail)
    _subscribe(dict(TG_FIRST_ROUND))
    await backfill_flow.run_init_baseline_after_subscribe(chat_id=CHAT_ID, list_key=LIST_KEY)
    await backfill_flow.run_include_current_once_after_subscribe(chat_id=CHAT_ID, list_key=LIST_KEY, limit=10)
    assert sorted(ext.created) == ["102", "103"]

    fail.clear()
    _make_retry_due("101")
    await _poll()

    assert attempts.count("101") == 2, "「包含当前」里失败的条目同样交给轮询重试，不因为记成基线就再也不管"
    assert sorted(ext.created) == ["101", "102", "103"]


# ---------------------------------------------------------------- 网页新建订阅：首轮只追新、可选带上当前前 N 名、重复添加不覆盖


async def _drain_background_tasks() -> None:
    current = asyncio.current_task()
    pending = [task for task in asyncio.all_tasks() if task is not current and not task.done()]
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


@pytest.mark.asyncio
async def test_web_new_subscription_tracks_only_items_added_after_subscribing(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    result = await HotlistUsecase().add_subscription(chat_id=CHAT_ID, list_url=LIST_KEY, filters={"auto_rules": {}})
    await _drain_background_tasks()

    assert result["already_subscribed"] is False
    filters = _filters()
    assert filters["sub_policy"] == "new_only"
    assert filters["baseline_ready"] is True, "基线在后台做完"
    await _poll()
    assert ext.created == [], "订阅时已在榜上的条目不建"

    ext.douban.items.append(("104", "订阅后上榜"))
    await _poll()
    assert ext.created == ["104"]


@pytest.mark.asyncio
async def test_re_adding_existing_subscription_keeps_progress_and_rules(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    kept = {"auto_rules": {"media": "movie"}, "backfill_cursor": 40, "page_size": 20, "baseline_ready": True, "notify_new_items": False}
    _subscribe(dict(kept))
    before = _filters()

    result = await HotlistUsecase().add_subscription(chat_id=CHAT_ID, list_url=LIST_KEY, filters={"auto_rules": {}}, include_current=5)
    await _drain_background_tasks()

    assert result["already_subscribed"] is True
    assert _filters() == before, "进度、规则和暂停状态都不变"
    assert ext.created == [], "已订阅时不处理当前榜单"


@pytest.mark.asyncio
async def test_include_current_processes_top_n_through_rules_and_keeps_page_size(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    result = await HotlistUsecase().add_subscription(chat_id=CHAT_ID, list_url=LIST_KEY, filters={"auto_rules": {}}, include_current=2)

    assert sorted(ext.created) == ["101", "102"]
    assert result["include_current"]["created_ok"] == 2
    filters = _filters()
    assert filters["backfill_cursor"] == 2, "下次补抓从第 3 名接着"
    assert filters["page_size"] == 20, "前 N 名不改每页条数"
    assert filters["baseline_ready"] is True

    await _poll()
    assert sorted(ext.created) == ["101", "102"], "第 3 名属于订阅时的基线，轮询不补建"


@pytest.mark.asyncio
async def test_include_current_follows_subscription_rules(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    await HotlistUsecase().add_subscription(chat_id=CHAT_ID, list_url=LIST_KEY, filters={"auto_rules": {"auto_top_n": 1}}, include_current=3)

    assert ext.created == ["101"], "订阅规则只要第 1 名"


@pytest.mark.parametrize(("raw", "expected"), [(None, 0), ("", 0), ("abc", 0), (-3, 0), (0, 0), (7, 7), ("12", 12), (80, 50)])
def test_include_current_is_clamped_to_zero_to_fifty(raw: Any, expected: int) -> None:
    from services.hotlist.usecases import clamp_include_current

    assert clamp_include_current(raw) == expected


def test_add_endpoint_passes_include_current_and_reports_already_subscribed(real_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOTLIST_ENABLED", "false")
    reload_settings()
    seen_calls: list[dict[str, Any]] = []

    async def _add(self: Any, **kwargs: Any) -> dict[str, Any]:
        seen_calls.append(kwargs)
        return {"already_subscribed": True}

    from services.hotlist.usecases import HotlistUsecase

    monkeypatch.setattr(HotlistUsecase, "add_subscription", _add)
    app = create_app()
    app.dependency_overrides[get_admin_user] = _admin_user
    with TestClient(app) as client:
        resp = client.post("/admin/api/hotlist/add", json={"chat_id": CHAT_ID, "list_key": LIST_KEY, "include_current": 10})

    assert resp.status_code == 200, resp.text
    payload = resp.json()
    data = payload["data"] if payload.get("success") is True else payload
    assert data["already_subscribed"] is True
    assert seen_calls[0]["include_current"] == 10


# ---------------------------------------------------------------- 补抓：已建过的不重复建；游标到底回到第 1 名；恢复时回退游标


@pytest.mark.asyncio
async def test_backfill_rewalk_skips_items_already_created(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    _subscribe({})
    await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)
    hotlist_store.patch_subscription_system_filters(chat_id=CHAT_ID, list_key=LIST_KEY, patch={"backfill_cursor": 0})
    ext.douban.items.insert(0, ("100", "新上榜"))

    result = await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)

    assert sorted(ext.created) == ["100", "101", "102", "103"], "重走同一段名次时，之前已建成功的不再调 MediaHelp（否则又推一条「已订阅」）"
    assert result["created_ok"] == 1
    assert result["already"] == 3
    assert result["skipped"] == 0, "已建过的不算「不符合规则」"


@pytest.mark.asyncio
async def test_backfill_rewalk_retries_items_that_failed_before(ext: Externals, monkeypatch: pytest.MonkeyPatch) -> None:
    from services.hotlist.usecases import HotlistUsecase

    fail = {"102"}
    attempts = _failing_resolver(monkeypatch, ext, fail)
    _subscribe({})
    await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)
    fail.clear()
    hotlist_store.patch_subscription_system_filters(chat_id=CHAT_ID, list_key=LIST_KEY, patch={"backfill_cursor": 0})

    result = await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)

    assert attempts.count("102") == 2, "上次失败的条目，手动补抓时照样再试"
    assert result["created_ok"] == 1
    assert result["already"] == 2


@pytest.mark.asyncio
async def test_backfill_past_the_end_wraps_cursor_back_to_first_rank(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    _subscribe({"backfill_cursor": 40})

    result = await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)

    assert result["empty"] is True
    assert result["wrapped"] is True
    assert result["next_cursor"] == 0
    assert _filters()["backfill_cursor"] == 0, "到了榜单末尾，游标回到第 1 名；排名变动后挤到前面的条目还能补抓到"
    assert ext.created == []

    again = await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)
    assert again["start"] == 0
    assert sorted(ext.created) == ["101", "102", "103"]


@pytest.mark.asyncio
async def test_backfill_of_empty_list_from_first_rank_does_not_report_wrap(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    ext.douban.items = []
    _subscribe({})

    result = await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)

    assert result["empty"] is True
    assert result["wrapped"] is False
    assert _filters().get("backfill_cursor", 0) == 0, "从第 1 名起就是空榜，游标不动"


@pytest.mark.asyncio
async def test_resume_rewinds_backfill_so_items_listed_while_paused_are_reachable(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    ext.douban.items = [("101", "电影101")]
    _subscribe({"notify_new_items": False})
    await _poll()
    ext.douban.items.insert(0, ("105", "暂停期间上榜"))
    await _poll()
    assert ext.created == []
    hotlist_store.patch_subscription_system_filters(chat_id=CHAT_ID, list_key=LIST_KEY, patch={"backfill_cursor": 20})

    result = await HotlistUsecase().patch_subscription(chat_id=CHAT_ID, list_key=LIST_KEY, patch={"notify_new_items": True})

    assert result["backfill_reset"] is True
    assert result["paused_pending"] == 2
    assert _filters()["backfill_cursor"] == 0, "暂停期间上榜的排在游标前面也要补抓得到"
    await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)
    assert sorted(ext.created) == ["101", "105"]


@pytest.mark.asyncio
async def test_resume_keeps_cursor_when_nothing_was_listed_while_paused(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    _subscribe({"notify_new_items": False, "backfill_cursor": 20})

    result = await HotlistUsecase().patch_subscription(chat_id=CHAT_ID, list_key=LIST_KEY, patch={"notify_new_items": True})

    assert result["backfill_reset"] is False
    assert _filters()["backfill_cursor"] == 20


@pytest.mark.asyncio
async def test_resume_keeps_cursor_when_paused_items_were_already_created(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    _subscribe({"notify_new_items": False})
    await _poll()
    await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)
    assert sorted(ext.created) == ["101", "102", "103"]

    result = await HotlistUsecase().patch_subscription(chat_id=CHAT_ID, list_key=LIST_KEY, patch={"notify_new_items": True})

    assert result["backfill_reset"] is False, "暂停期间上榜的都已手动补抓建好，恢复时不用回退"
    assert _filters()["backfill_cursor"] == 20


@pytest.mark.asyncio
async def test_non_resume_patch_does_not_touch_cursor(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    _subscribe({"notify_new_items": False})
    await _poll()
    hotlist_store.patch_subscription_system_filters(chat_id=CHAT_ID, list_key=LIST_KEY, patch={"backfill_cursor": 20})

    result = await HotlistUsecase().patch_subscription(chat_id=CHAT_ID, list_key=LIST_KEY, patch={"auto_rules": {"min_rating": 7}})

    assert result["backfill_reset"] is False
    assert _filters()["backfill_cursor"] == 20


@pytest.mark.asyncio
async def test_backfill_passes_title_and_media_hints_to_resolver(ext: Externals, monkeypatch: pytest.MonkeyPatch) -> None:
    from services.hotlist.usecases import HotlistUsecase

    calls: dict[str, dict[str, Any]] = {}

    async def _resolve(subject_id: str, **kwargs: Any) -> tuple[bool, str]:
        calls[str(subject_id)] = kwargs
        return True, "ok"

    monkeypatch.setattr(backfill_flow, "resolve_and_subscribe", _resolve)
    _subscribe({})

    await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)

    assert calls["101"]["title_hint"] == "电影101", "和轮询一样带上标题，TMDB 按标题兜底时才认得准"
    assert calls["101"]["prefer_media_type"] == "movie"


# ---------------------------------------------------------------- TG：重新订阅不重置进度；「包含当前」按订阅规则、和基线串行


TG_PROGRESS = {
    "auto_rules": {"min_rating": 7},
    "backfill_cursor": 40,
    "page_size": 20,
    "baseline_ready": True,
    "baseline_attempts": 1,
    "sub_policy": "new_only",
}


def _capture_tasks(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any]]:
    import core.task_registry as task_registry

    scheduled: list[tuple[str, Any]] = []

    def _create_task_logged(coro: Any, *, name: str | None = None, log: Any = None) -> None:
        scheduled.append((str(name or ""), coro))

    monkeypatch.setattr(task_registry, "create_task_logged", _create_task_logged)
    return scheduled


def _panel_harness(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, list[str]]:
    from tg_bot.features.hotlist import ui_router_flow as flow

    answers: list[str] = []

    async def _answer(_cb_id: str, text: str, *_args: Any, **_kwargs: Any) -> None:
        answers.append(str(text))

    async def _render(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(flow, "tg_answer_callback", _answer)
    monkeypatch.setattr(flow, "_render_panel", _render)
    return flow, answers


async def _press(flow: Any, action: str) -> None:
    ctx = flow.HotlistCallbackContext(
        cb_id="cb-1", chat_id=CHAT_ID, user_id=7, message_id=9, token="t", action=flow.HotlistAction(name=action), view="main", chat_type="private"
    )
    view_state = flow.HotlistViewState(
        owner_id=CHAT_ID, chat_type="private", list_key=LIST_KEY, list_url=canonical_list_url(LIST_KEY), panel_back_token=None, token="t", view="main"
    )
    await flow._handle_subscribe_action(ctx, view_state)


@pytest.mark.asyncio
async def test_tg_command_re_add_keeps_progress_and_rules(ext: Externals, monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hotlist import commands

    _subscribe(dict(TG_PROGRESS))
    before = _filters()
    texts: list[str] = []

    async def _send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        texts.append(str(text))

    monkeypatch.setattr(commands, "tg_send_message", _send)
    monkeypatch.setattr(commands, "_owner_chat_id", lambda chat_id: chat_id)
    scheduled = _capture_tasks(monkeypatch)

    await commands.handle_cmd_hotlist_add(CHAT_ID, 7, "private", f"/hotlist_add {canonical_list_url(LIST_KEY)}")

    assert _filters() == before, "重新订阅不重置补抓游标、基线和规则"
    assert scheduled == []
    assert len(texts) == 1 and "已经订阅过" in texts[0] and "进度和规则都保留" in texts[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["sub", "sub_include"])
async def test_tg_panel_re_subscribe_keeps_progress_and_rules(ext: Externals, monkeypatch: pytest.MonkeyPatch, action: str) -> None:
    _subscribe(dict(TG_PROGRESS))
    before = _filters()
    flow, answers = _panel_harness(monkeypatch)
    scheduled = _capture_tasks(monkeypatch)

    await _press(flow, action)

    assert _filters() == before, "面板上的旧「订阅」按钮再点一次，也不重置进度"
    assert scheduled == [], "已订阅时不重做基线、不再处理当前榜单"
    assert answers and "已经订阅过" in answers[0]


@pytest.mark.asyncio
async def test_tg_subscribe_include_current_runs_baseline_then_rules_in_one_task(ext: Externals, monkeypatch: pytest.MonkeyPatch) -> None:
    flow, answers = _panel_harness(monkeypatch)
    scheduled = _capture_tasks(monkeypatch)

    await _press(flow, "sub_include")

    names = [name for name, _coro in scheduled]
    assert names == ["hotlist_first_round"], "基线和处理当前榜单放在同一个任务里先后跑，不再并发两个任务"
    assert answers == ["✅ 已订阅"]
    # 订阅建好、任务还没跑时规则已生效：「包含当前」要按订阅规则走，不是固定建前 10 名
    hotlist_store.patch_subscription_filters(chat_id=CHAT_ID, list_key=LIST_KEY, patch={"top_n": 1})
    await scheduled[0][1]

    assert ext.created == ["101"]
    filters = _filters()
    assert filters["baseline_ready"] is True
    await _poll()
    assert ext.created == ["101"], "其余当前在榜的属于订阅时的基线，轮询不补建"


@pytest.mark.asyncio
async def test_tg_plain_subscribe_only_builds_baseline(ext: Externals, monkeypatch: pytest.MonkeyPatch) -> None:
    flow, _answers = _panel_harness(monkeypatch)
    scheduled = _capture_tasks(monkeypatch)

    await _press(flow, "sub")

    assert [name for name, _coro in scheduled] == ["hotlist_baseline"]
    await scheduled[0][1]
    assert ext.created == []
    assert _filters()["baseline_ready"] is True


@pytest.mark.asyncio
async def test_items_beyond_top_n_are_counted_as_skipped(ext: Externals) -> None:
    from services.hotlist.usecases import HotlistUsecase

    _subscribe({"top_n": 1})

    result = await HotlistUsecase().backfill_next(chat_id=CHAT_ID, list_key=LIST_KEY)

    assert ext.created == ["101"]
    assert result["skipped"] == 2, "排在「只取前 N 名」之外的也是不符合规则，汇总里要算进跳过（真实豆瓣跑出来是「跳过 0」）"
