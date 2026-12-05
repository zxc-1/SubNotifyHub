"""Backfill of subscription artwork from TMDB, for subscriptions saved before migration 019."""

import json
import sqlite3
from contextlib import closing

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.migrations import apply_migrations

pytestmark = pytest.mark.asyncio

_FILM = {"id": 1, "title": "Film", "release_date": "2021-05-01", "poster_path": "/film.jpg", "backdrop_path": "/film-wide.jpg"}
# 不是 TMDB 相对路径的海报不认，年份照写
_SHOW = {"id": 2, "name": "Show", "first_air_date": "2019-01-01", "poster_path": "https://image.example/show.jpg"}


class _Tmdb:
    def __init__(self, replies):
        self.replies, self.calls = replies, []

    async def details(self, media_type, tmdb_id):
        self.calls.append((media_type, tmdb_id))
        reply = self.replies[tmdb_id]
        if isinstance(reply, MediaWorkflowError):
            raise reply
        return reply


async def _database(tmp_path):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
            "VALUES ('binding','pan115','principal','env','verified',0)"
        )
        rows = (("a", "movie", 1, None), ("b", "tv", 2, None), ("c", "tv", 3, "/kept.jpg"), ("d", "movie", 4, None))
        for subscription_id, media_type, tmdb_id, poster in rows:
            conn.execute(
                """INSERT INTO mw_subscriptions(subscription_id,owner_key,created_by,created_origin,media_type,tmdb_id,title,binding_id,target_root_id,
                       selection_json,policy_json,lifecycle,completion,created_at_ms,updated_at_ms,poster_path)
                   VALUES (?,'library:default','admin:test','admin_api',?,?,'Title','binding','root','{}','{}','active','unknown',0,0,?)""",
                (subscription_id, media_type, tmdb_id, poster),
            )
        conn.commit()
    return path


def _artwork(path):
    with closing(sqlite3.connect(path)) as conn:
        return {row[0]: row[1:] for row in conn.execute("SELECT subscription_id,poster_path,backdrop_path,year,revision FROM mw_subscriptions")}


async def _backfill(path, tmdb, **kwargs):
    from services.media_workflows.db import Db
    from services.media_workflows.subscriptions.artwork import backfill_artwork

    db = await Db.open(path)
    try:
        return await backfill_artwork(db, tmdb, **kwargs)
    finally:
        await db.close()


async def test_backfill_reads_only_subscriptions_without_artwork_and_keeps_going_after_a_failure(tmp_path):
    path = await _database(tmp_path)
    tmdb = _Tmdb({1: _FILM, 2: _SHOW, 4: MediaWorkflowError("UPSTREAM_ERROR", "TMDB 查询失败", retryable=True)})
    result = await _backfill(path, tmdb)
    assert tmdb.calls == [("movie", 1), ("tv", 2), ("movie", 4)]
    assert result == {"checked": 3, "filled": 2, "failed": [{"subscription_id": "d", "code": "UPSTREAM_ERROR", "message": "TMDB 查询失败"}]}
    assert _artwork(path) == {
        "a": ("/film.jpg", "/film-wide.jpg", 2021, 1),
        "b": (None, None, 2019, 1),
        "c": ("/kept.jpg", None, None, 1),
        "d": (None, None, None, 1),
    }


async def test_backfill_refresh_rereads_every_subscription(tmp_path):
    path = await _database(tmp_path)
    tmdb = _Tmdb({1: _FILM, 2: _SHOW, 3: {"id": 3, "name": "Other", "first_air_date": "2020-02-02", "poster_path": "/new.jpg"}, 4: _FILM | {"id": 4}})
    result = await _backfill(path, tmdb, refresh=True)
    assert [call[1] for call in tmdb.calls] == [1, 2, 3, 4]
    assert result == {"checked": 4, "filled": 4, "failed": []}
    assert _artwork(path)["c"] == ("/new.jpg", None, 2020, 1)


async def test_backfill_command_prints_the_summary_and_fails_when_any_subscription_failed(tmp_path, monkeypatch, capsys):
    from tools import media_workflows_artwork

    path = await _database(tmp_path)
    monkeypatch.setattr(media_workflows_artwork, "_tmdb", lambda: _Tmdb({1: _FILM, 2: _SHOW, 4: _FILM | {"id": 4}}))
    assert await _run(media_workflows_artwork, ["backfill", "--db", str(path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"checked": 3, "filled": 3, "failed": []}

    gone = {1: _FILM, 2: _SHOW, 3: MediaWorkflowError("NOT_FOUND", "TMDB 条目不存在"), 4: _FILM | {"id": 4}}
    monkeypatch.setattr(media_workflows_artwork, "_tmdb", lambda: _Tmdb(gone))
    assert await _run(media_workflows_artwork, ["backfill", "--db", str(path)]) == 0  # 都有图了，没有要补的
    assert json.loads(capsys.readouterr().out)["checked"] == 0
    assert await _run(media_workflows_artwork, ["backfill", "--db", str(path), "--refresh"]) == 1
    assert json.loads(capsys.readouterr().out)["failed"][0]["code"] == "NOT_FOUND"


async def test_backfill_command_refuses_a_database_that_is_not_migrated(tmp_path, capsys):
    from tools import media_workflows_artwork

    assert await _run(media_workflows_artwork, ["backfill", "--db", str(tmp_path / "absent.db")]) == 1
    assert capsys.readouterr().err.startswith("MEDIA_SCHEMA_REQUIRED")
    assert not (tmp_path / "absent.db").exists()


async def _run(module, argv):
    import asyncio

    # the command calls asyncio.run itself, so it runs in a worker thread with its own loop
    return await asyncio.to_thread(module.main, argv)
