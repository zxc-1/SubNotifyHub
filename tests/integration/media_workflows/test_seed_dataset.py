"""Development seed: a throwaway native media dataset built offline through the real API and job handlers."""

import contextlib
import io
import json
import socket
import sqlite3
from contextlib import closing

import httpx
import pytest

from tools import media_workflows_seed as seed


def _rows(path, sql, params=()):
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as conn:
        return conn.execute(sql, params).fetchall()


def _states(path):
    return dict(_rows(path, "SELECT job_id,state FROM mw_jobs"))


@pytest.fixture
def seeded(tmp_path):
    data = tmp_path / "data"
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert seed.main(["--data-dir", str(data), "--base-url", "http://127.0.0.1:18051"]) == 0
    return data.resolve(), json.loads(out.getvalue())


def test_refuses_a_data_dir_that_is_not_empty(tmp_path, capsys):
    (tmp_path / "keep.txt").write_text("user data", encoding="utf-8")
    assert seed.main(["--data-dir", str(tmp_path)]) == 1
    assert capsys.readouterr().err.startswith("DATA_DIR_NOT_EMPTY")
    assert [path.name for path in tmp_path.iterdir()] == ["keep.txt"]


def test_network_guard_refuses_and_records_every_connection_then_restores_sockets():
    original = socket.socket.connect, socket.create_connection, socket.getaddrinfo
    with seed.network_blocked() as attempts:
        with pytest.raises(OSError):
            socket.create_connection(("127.0.0.1", 9))
        with pytest.raises(OSError):
            socket.getaddrinfo("api.themoviedb.org", 443)
        assert len(attempts) == 2
    assert (socket.socket.connect, socket.create_connection, socket.getaddrinfo) == original


def test_seed_covers_subscriptions_jobs_analysis_and_strm_with_the_queue_paused(seeded):
    data, summary = seeded
    db = data / "media_workflows" / "runtime.db"
    assert summary["database"] == str(db) and (data / "media_workflows" / "keyring.json").is_file()
    assert {row[0] for row in _rows(db, "SELECT state FROM mw_jobs")} >= {"succeeded", "partial_success", "failed", "waiting_retry", "queued"}
    assert summary["jobs"] == dict(_rows(db, "SELECT state,count(*) FROM mw_jobs GROUP BY state"))
    assert _rows(db, "SELECT queue_paused,scheduler_paused FROM mw_runtime_control") == [(1, 1)]
    # 种子账号的凭据来源不是 CLOUD115_COOKIE：拿真实后端打开时网盘操作直接拒绝，不会读真 Cookie
    assert [ref.startswith("settings:CLOUD115_COOKIE:") for (ref,) in _rows(db, "SELECT credential_ref FROM mw_bindings")] == [False]
    assert _rows(db, "SELECT count(*) FROM mw_outbox") == [(0,)]

    artwork = _rows(db, "SELECT title,poster_path,backdrop_path,year,lifecycle FROM mw_subscriptions ORDER BY title")
    assert len(artwork) == summary["subscriptions"] == 4
    assert [row[1] is not None for row in artwork].count(True) == 3, "the three subscriptions that ran recorded TMDB artwork"
    assert {row[4] for row in artwork} >= {"active", "paused"}
    assert _rows(db, "SELECT count(*) FROM mw_analyses") != [(0,)]

    strm = data / "strm"
    files = sorted(path.relative_to(strm).as_posix() for path in strm.rglob("*.strm"))
    assert files and len(files) == summary["artifacts"]
    committed = {row[0] for row in _rows(db, "SELECT relative_path FROM mw_artifacts WHERE state='committed'")}
    assert committed == set(files)
    assert all((strm / name).read_text(encoding="utf-8").startswith("http://127.0.0.1:18051/") for name in files)
    assert "uvicorn app:app" in summary["start_backend"] and f"MEDIA_WORKFLOWS_DB_PATH={db}" in summary["start_backend"]


@pytest.mark.asyncio
async def test_the_real_runtime_serves_the_seed_offline_and_refuses_drive_operations(seeded):
    from core.cache.poster_cache import PosterCache
    from tests.media_workflows_support import build_test_app

    data, summary = seeded
    db = data / "media_workflows" / "runtime.db"
    before = _states(db)
    app = build_test_app(db, enabled=True, allowed_roots=[data / "strm"])
    app.state.poster_cache = PosterCache(data / "poster_cache")
    with seed.network_blocked() as attempts:
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://seed.test") as client:
            runtime = app.state.media_workflows
            subscriptions = (await client.get("/api/media/subscriptions")).json()["data"]["items"]
            health = (await client.get("/api/media/health")).json()["data"]
            listing = await client.get("/api/media/directories", params={"binding_id": summary["binding_id"], "parent_id": "0"})
            # 暂停领取不挡在途的外部任务：下载会被继续跟进，网盘被拒绝，任务原样等着
            for _ in range(5):
                if not await runtime.run_once(runtime.jobs.clock()):
                    break
    posters = sorted(item["poster_url"] for item in subscriptions if item["poster_url"])
    assert len(posters) == 3 and all(url.startswith("/poster_cache/") for url in posters), posters
    assert (health["queue_paused"], health["scheduler_paused"]) == (summary["queue_paused"], summary["scheduler_paused"]) == (True, True)
    assert listing.json()["error"]["code"] == "CREDENTIAL_UNAVAILABLE", listing.text
    assert _states(db) == before, "the paused queue keeps every seeded job where the seed left it"
    assert attempts == []
