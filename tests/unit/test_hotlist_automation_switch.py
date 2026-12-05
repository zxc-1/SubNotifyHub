"""热榜自动化开关 HOTLIST_AUTOMATION_ENABLED（默认关）：关着时默认路径和 main 一样，不建表、不读写黑名单和运行记录、
不出 TMDB 榜单、自动化接口回 404；打开后才是每轮上限、Emby 跳过、黑名单、TMDB 榜单和运行记录。"""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import httpx
import pytest

from douban_hotlist import automation, pending_flow, poll_fetch, store_automation_ops
from douban_hotlist.builtins import get_builtin_lists
from settings.runtime import reload_settings
from tests.unit.test_hotlist_pending_reliability import env as _env
from tests.unit.test_hotlist_pending_reliability import poll, sub
from tg_bot.storage import db

env = _env
_AUTOMATION_TABLES = {"douban_hotlist_blacklist", "douban_hotlist_runs"}


def _forbid(*_args, **_kwargs):
    raise AssertionError("热榜自动化关着时不能碰这些存储")


@pytest.fixture
def automation_storage_forbidden(monkeypatch):
    for name in ("add_blacklist", "is_blacklisted", "list_blacklist", "list_runs", "record_run", "remove_blacklist"):
        monkeypatch.setattr(store_automation_ops, name, _forbid)
    monkeypatch.setattr(automation, "_settings_path", _forbid)


def _tables() -> set[str]:
    with sqlite3.connect(db._db_path()) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_the_switch_is_off_by_default_and_read_from_settings(env, monkeypatch):
    assert automation.enabled() is False
    monkeypatch.setenv("HOTLIST_AUTOMATION_ENABLED", "true")
    reload_settings()
    assert automation.enabled() is True


def test_while_off_the_database_has_no_automation_tables_and_they_appear_on_first_use(env, monkeypatch):
    assert not _tables() & _AUTOMATION_TABLES
    monkeypatch.setattr(automation, "enabled", lambda: True)
    assert store_automation_ops.list_blacklist() == [] and store_automation_ops.list_runs()["total"] == 0
    assert _tables() >= _AUTOMATION_TABLES


@pytest.mark.asyncio
async def test_while_off_tmdb_charts_are_hidden_and_never_fetched(env, monkeypatch):
    assert not [item["key"] for item in get_builtin_lists() if item["key"].startswith("tmdb_")]

    async def forbid_tmdb(**_kwargs):
        raise AssertionError("热榜自动化关着时不能抓 TMDB 榜单")

    monkeypatch.setattr(poll_fetch, "fetch_tmdb_list", forbid_tmdb)
    assert await poll_fetch.fetch_and_parse_page(list_key="tmdb_movie_popular", list_url="https://www.themoviedb.org/movie") is None
    monkeypatch.setattr(automation, "enabled", lambda: True)
    assert [item["key"] for item in get_builtin_lists() if item["key"].startswith("tmdb_")]


@pytest.mark.asyncio
async def test_while_off_a_default_douban_round_creates_as_on_main_without_automation_storage(env, automation_storage_forbidden):
    sub({"auto_rules": {}})
    await poll()
    assert env["created"] == ["42"]
    assert await automation.admission(tmdb_id=42, media_type="movie") is None
    assert automation.load_settings() == automation.DEFAULT_SETTINGS
    with automation.poll_round() as budget:
        assert budget.limit == 0
    pending_flow._record_history(SimpleNamespace(counts={}, run_id="r", chat_id=1, list_key="k", source="poll", reason="", started_ts=1.0))


@pytest.mark.asyncio
async def test_while_off_the_automation_api_is_absent(env):
    from fastapi import FastAPI

    from admin.routes_base import get_admin_user
    from admin.routes_hotlist_automation import router

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "admin"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for method, path in (("GET", ""), ("PUT", ""), ("GET", "/blacklist"), ("POST", "/blacklist"), ("GET", "/runs")):
            response = await client.request(method, "/admin/api/hotlist/automation" + path, json={})
            assert response.status_code == 404, (method, path, response.text)
