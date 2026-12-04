from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from crawler.db.sqlite import create_sqlite_pool, run_ddl

REPO_ROOT = Path(__file__).resolve().parents[2]
DDL_PATH = REPO_ROOT / "crawler" / "db" / "ddl_sqlite.sql"


def _unwrap_success(obj: Any) -> dict[str, Any]:
    data = obj
    if isinstance(data, dict) and "success" in data:
        assert data.get("success") is True, data
        data = data.get("data")
    assert isinstance(data, dict), data
    if "ok" in data:
        assert data.get("ok") is True, data
        return data
    assert "data" in data and "meta" in data, data
    return data


def _posters_rows(body: Any) -> list[dict[str, Any]]:
    """GET /posters 现返回 data={items, total}；取出 items 列表。"""
    data = (body or {}).get("data") if isinstance(body, dict) else None
    if isinstance(data, dict):
        return list(data.get("items") or [])
    return list(data or [])


def _admin_user(_request: Request) -> str:
    return "admin"


def _run(coro):
    return asyncio.run(coro)


def test_sqlite_home_and_items_endpoints_regression(tmp_path) -> None:
    async def _setup():
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL_PATH)
        await pool.execute(
            """
            INSERT INTO public.article
              (tid, source, title, publish_date, magnet, preview_images, detail_url, size,
               section, category, created_at, updated_at, sub_type, number)
            VALUES
              ($1, $2, $3, $4, $5, $6, $7, $8,
               $9, $10, now(), now(), $11, $12)
            """,
            101,
            "sehuatang",
            "片源 A",
            "2026-03-14",
            "magnet:?xt=urn:btih:aaa",
            "https://img.example/a.jpg",
            "https://site.example/detail/101",
            1024,
            "国产原创",
            "国产原创",
            "movie",
            "1",
        )
        await pool.execute(
            """
            INSERT INTO public.article
              (tid, source, title, publish_date, magnet, preview_images, detail_url, size,
               section, category, created_at, updated_at, sub_type, number)
            VALUES
              ($1, $2, $3, $4, $5, $6, $7, $8,
               $9, $10, now(), now(), $11, $12)
            """,
            102,
            "t66y",
            "片源 B",
            "2026-03-14",
            "magnet:?xt=urn:btih:bbb",
            "https://img.example/b.jpg",
            "https://site.example/detail/102",
            2048,
            "高清中文字幕",
            "高清中文字幕",
            "movie",
            "2",
        )
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks
              (id, article_id, deliver_to, magnet, save_path, status, run_after, created_at, updated_at)
            VALUES
              ($1, $2, $3, $4, $5, $6, now(), now(), now())
            """,
            "task-101",
            1,
            "cd2",
            "magnet:?xt=urn:btih:aaa",
            "/downloads",
            "success",
        )
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks
              (id, article_id, deliver_to, magnet, save_path, status, run_after, created_at, updated_at)
            VALUES
              ($1, $2, $3, $4, $5, $6, now(), now(), now())
            """,
            "task-102",
            2,
            "115",
            "magnet:?xt=urn:btih:bbb",
            "/downloads",
            "pending",
        )
        return pool

    pool = _run(_setup())
    app = create_app()
    app.dependency_overrides[get_admin_user] = _admin_user
    try:
        with TestClient(app) as client:
            client.app.state.crawler_db_pool = pool

            r = client.get("/admin/crawler/api/stats/section-stock?source=sht")
            assert r.status_code == 200
            body = r.json()
            assert body.get("success") is True, body
            sections = body.get("data") or []
            assert any(str(s.get("name")) == "国产原创" for s in sections)

            r = client.get("/admin/crawler/api/posters?source=sehuatang")
            assert r.status_code == 200
            body = r.json()
            assert body.get("success") is True, body
            rows = _posters_rows(body)
            assert len(rows) >= 1
            row101 = next((x for x in rows if str(x.get("tid")) == "101"), None)
            assert row101 is not None
            assert str(row101.get("tid")) == "101"
            assert str(row101.get("status")) == "delivered"
            assert str(row101.get("source")) == "sehuatang"
            assert str(row101.get("cover")).startswith("/admin/crawler/api/posters/")

            r = client.get("/admin/crawler/api/posters?source=t66y")
            assert r.status_code == 200
            body = r.json()
            assert body.get("success") is True, body
            rows = _posters_rows(body)
            row102 = next((x for x in rows if str(x.get("tid")) == "102"), None)
            assert row102 is not None
            assert str(row102.get("status")) == "queued"

            r = client.get("/admin/crawler/api/posters?q=101")
            assert r.status_code == 200
            body = r.json()
            assert body.get("success") is True, body
            rows = _posters_rows(body)
            row101_by_tid = next((x for x in rows if str(x.get("tid")) == "101"), None)
            assert row101_by_tid is not None
            assert str(row101_by_tid.get("title")) == "片源 A"

            r = client.get("/admin/crawler/api/posters?q=片源 B")
            assert r.status_code == 200
            body = r.json()
            assert body.get("success") is True, body
            rows = _posters_rows(body)
            row102_by_title = next((x for x in rows if str(x.get("tid")) == "102"), None)
            assert row102_by_title is not None
            assert str(row102_by_title.get("title")) == "片源 B"
    finally:
        _run(pool.close())


def test_admin_deliver_requeues_failed_sqlite_task(tmp_path, monkeypatch) -> None:
    async def _setup():
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL_PATH)
        await pool.execute(
            """
            INSERT INTO public.article
              (tid, source, title, publish_date, magnet, preview_images, detail_url, size,
               section, category, created_at, updated_at, sub_type, number)
            VALUES
              ($1, $2, $3, $4, $5, $6, $7, $8,
               $9, $10, now(), now(), $11, $12)
            """,
            201,
            "sehuatang",
            "失败重投条目",
            "2026-03-14",
            "magnet:?xt=urn:btih:retry",
            "https://img.example/retry.jpg",
            "https://site.example/detail/201",
            1024,
            "国产原创",
            "国产原创",
            "movie",
            "1",
        )
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks
              (id, article_id, deliver_to, magnet, save_path, status, run_after, last_error, created_at, updated_at)
            VALUES
              ($1, $2, $3, $4, $5, $6, now(), $7, now(), now())
            """,
            "task-retry-201",
            1,
            "115",
            "magnet:?xt=urn:btih:retry",
            "/downloads",
            "failed",
            "boom",
        )
        return pool

    monkeypatch.setattr(
        "crawler.config.load_crawler_config",
        lambda: type(
            "Cfg",
            (),
            {
                "deliver_115_enabled": True,
                "deliver_115_save_path": "/downloads",
                "deliver_cd2_enabled": False,
                "deliver_cd2_save_path": "",
                "deliver_notify_enabled": True,
            },
        )(),
    )
    monkeypatch.setattr("services.crawler.admin_runtime_snapshot.build_ui_config", lambda: {})

    pool = _run(_setup())
    app = create_app()
    app.dependency_overrides[get_admin_user] = _admin_user
    try:
        with TestClient(app) as client:
            client.app.state.crawler_db_pool = pool

            r = client.post("/admin/crawler/api/posters/deliver?id=1")
            assert r.status_code == 200
            body = r.json()
            assert body.get("success") is True, body
            payload = body.get("data") or {}
            assert payload["queued"] is True
            assert payload["result"]["requeued"] is True

            r = client.get("/admin/crawler/api/posters")
            assert r.status_code == 200
            rows = _posters_rows(r.json())
            row = next(x for x in rows if str(x.get("tid")) == "201")
            assert row["status"] == "queued"

            task = _run(
                pool.fetchone(
                    """
                    SELECT status, attempt, last_error, finished_at
                    FROM crawler.crawler_delivery_tasks
                    WHERE id=$1
                    """,
                    "task-retry-201",
                )
            )
            assert task["status"] == "pending"
            assert int(task["attempt"] or 0) == 0
            assert task["last_error"] is None
            assert task["finished_at"] is None
    finally:
        _run(pool.close())


def test_posters_failed_filter_excludes_articles_whose_effective_status_is_queued(tmp_path) -> None:
    async def _setup():
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL_PATH)
        await pool.execute(
            """
            INSERT INTO public.article
              (tid, source, title, publish_date, magnet, preview_images, detail_url, size,
               section, category, created_at, updated_at, sub_type, number)
            VALUES
              ($1, $2, $3, $4, $5, $6, $7, $8,
               $9, $10, now(), now(), $11, $12)
            """,
            301,
            "sehuatang",
            "失败后已重新排队",
            "2026-03-14",
            "magnet:?xt=urn:btih:queuedafterfailed",
            "https://img.example/queued.jpg",
            "https://site.example/detail/301",
            1024,
            "国产原创",
            "国产原创",
            "movie",
            "1",
        )
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks
              (id, article_id, deliver_to, magnet, save_path, status, run_after, last_error, created_at, updated_at)
            VALUES
              ($1, $2, $3, $4, $5, $6, now(), $7, datetime('now', '-2 minutes'), datetime('now', '-2 minutes'))
            """,
            "task-failed-301",
            1,
            "115",
            "magnet:?xt=urn:btih:queuedafterfailed",
            "/downloads",
            "failed",
            "boom",
        )
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks
              (id, article_id, deliver_to, magnet, save_path, status, run_after, created_at, updated_at)
            VALUES
              ($1, $2, $3, $4, $5, $6, now(), datetime('now', '-1 minutes'), datetime('now', '-1 minutes'))
            """,
            "task-pending-301",
            1,
            "115",
            "magnet:?xt=urn:btih:queuedafterfailed",
            "/downloads/retry",
            "pending",
        )
        return pool

    pool = _run(_setup())
    app = create_app()
    app.dependency_overrides[get_admin_user] = _admin_user
    try:
        with TestClient(app) as client:
            client.app.state.crawler_db_pool = pool

            failed_resp = client.get("/admin/crawler/api/posters?status=failed")
            assert failed_resp.status_code == 200
            failed_rows = _posters_rows(failed_resp.json())
            assert not any(str(row.get("tid")) == "301" for row in failed_rows)

            queued_resp = client.get("/admin/crawler/api/posters?status=queued")
            assert queued_resp.status_code == 200
            queued_rows = _posters_rows(queued_resp.json())
            queued_row = next(row for row in queued_rows if str(row.get("tid")) == "301")
            assert queued_row["status"] == "queued"
    finally:
        _run(pool.close())


def test_posters_delivered_filter_excludes_articles_whose_latest_status_is_queued(tmp_path) -> None:
    async def _setup():
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL_PATH)
        await pool.execute(
            """
            INSERT INTO public.article
              (tid, source, title, publish_date, magnet, preview_images, detail_url, size,
               section, category, created_at, updated_at, sub_type, number)
            VALUES
              ($1, $2, $3, $4, $5, $6, $7, $8,
               $9, $10, now(), now(), $11, $12)
            """,
            302,
            "sehuatang",
            "成功后已重新排队",
            "2026-03-14",
            "magnet:?xt=urn:btih:queuedaftersuccess",
            "https://img.example/queued-success.jpg",
            "https://site.example/detail/302",
            1024,
            "国产原创",
            "国产原创",
            "movie",
            "1",
        )
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks
              (id, article_id, deliver_to, magnet, save_path, status, run_after, created_at, updated_at)
            VALUES
              ($1, $2, $3, $4, $5, $6, now(), datetime('now', '-2 minutes'), datetime('now', '-2 minutes'))
            """,
            "task-success-302",
            1,
            "115",
            "magnet:?xt=urn:btih:queuedaftersuccess",
            "/downloads/old-success",
            "success",
        )
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks
              (id, article_id, deliver_to, magnet, save_path, status, run_after, created_at, updated_at)
            VALUES
              ($1, $2, $3, $4, $5, $6, now(), datetime('now', '-1 minutes'), datetime('now', '-1 minutes'))
            """,
            "task-running-302",
            1,
            "115",
            "magnet:?xt=urn:btih:queuedaftersuccess",
            "/downloads/retry",
            "running",
        )
        return pool

    pool = _run(_setup())
    app = create_app()
    app.dependency_overrides[get_admin_user] = _admin_user
    try:
        with TestClient(app) as client:
            client.app.state.crawler_db_pool = pool

            delivered_resp = client.get("/admin/crawler/api/posters?status=delivered")
            assert delivered_resp.status_code == 200
            delivered_rows = _posters_rows(delivered_resp.json())
            assert not any(str(row.get("tid")) == "302" for row in delivered_rows)

            queued_resp = client.get("/admin/crawler/api/posters?status=queued")
            assert queued_resp.status_code == 200
            queued_rows = _posters_rows(queued_resp.json())
            queued_row = next(row for row in queued_rows if str(row.get("tid")) == "302")
            assert queued_row["status"] == "queued"
    finally:
        _run(pool.close())


def test_list_posters_filters_only_queued_rows(tmp_path) -> None:
    async def _setup():
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL_PATH)
        for tid, title, magnet in (
            (401, "待处理条目", "magnet:?xt=urn:btih:queuedonly"),
            (402, "已投递条目", "magnet:?xt=urn:btih:delivered"),
        ):
            await pool.execute(
                """
                INSERT INTO public.article
                  (tid, source, title, publish_date, magnet, preview_images, detail_url, size,
                   section, category, created_at, updated_at, sub_type, number)
                VALUES
                  ($1, $2, $3, $4, $5, $6, $7, $8,
                   $9, $10, now(), now(), $11, $12)
                """,
                tid,
                "sehuatang",
                title,
                "2026-03-14",
                magnet,
                f"https://img.example/{tid}.jpg",
                f"https://site.example/detail/{tid}",
                1024,
                "国产原创",
                "国产原创",
                "movie",
                str(tid),
            )
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks
              (id, article_id, deliver_to, magnet, save_path, status, run_after, created_at, updated_at)
            VALUES
              ($1, $2, $3, $4, $5, $6, now(), now(), now())
            """,
            "task-pending-401",
            1,
            "115",
            "magnet:?xt=urn:btih:queuedonly",
            "/downloads/queued",
            "pending",
        )
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks
              (id, article_id, deliver_to, magnet, save_path, status, run_after, created_at, updated_at)
            VALUES
              ($1, $2, $3, $4, $5, $6, now(), now(), now())
            """,
            "task-success-402",
            2,
            "115",
            "magnet:?xt=urn:btih:delivered",
            "/downloads/delivered",
            "success",
        )
        return pool

    pool = _run(_setup())
    app = create_app()
    app.dependency_overrides[get_admin_user] = _admin_user
    try:
        with TestClient(app) as client:
            client.app.state.crawler_db_pool = pool

            resp = client.get("/admin/crawler/api/posters?status=queued")
            assert resp.status_code == 200
            rows = _posters_rows(resp.json())
            assert {str(row.get("tid")) for row in rows} == {"401"}
            assert all(row.get("status") == "queued" for row in rows)
    finally:
        _run(pool.close())


def test_cd2_webhook_updates_sqlite_delivery_task(monkeypatch, tmp_path) -> None:
    async def _setup():
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL_PATH)
        await pool.execute(
            """
            INSERT INTO public.article
              (tid, source, title, publish_date, magnet, preview_images, detail_url, size,
               section, category, created_at, updated_at, sub_type, number)
            VALUES
              ($1, $2, $3, $4, $5, $6, $7, $8,
               $9, $10, now(), now(), $11, $12)
            """,
            301,
            "sehuatang",
            "Webhook 测试条目",
            "2026-03-14",
            "magnet:?xt=urn:btih:ccc",
            "https://img.example/c.jpg",
            "https://site.example/detail/301",
            4096,
            "国产原创",
            "国产原创",
            "movie",
            "3",
        )
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks
              (id, article_id, deliver_to, magnet, save_path, status, run_after, remote_task_id, created_at, updated_at)
            VALUES
              ($1, $2, 'cd2', $3, $4, 'submitted', now(), $5, now(), now())
            """,
            "task-cd2-1",
            1,
            "magnet:?xt=urn:btih:ccc",
            "/downloads",
            "remote-301",
        )
        return pool

    async def _noop_notify(*_args, **_kwargs) -> None:
        return None

    import dataclasses

    import crawler.config as crawler_config
    import crawler.delivery_notify as notify_mod

    monkeypatch.setattr(notify_mod, "try_notify_delivery", _noop_notify)
    # 没配 Secret 的回调一律 403，这里配上再带同一个 token 回调。
    real_load = crawler_config.load_crawler_config
    monkeypatch.setattr(crawler_config, "load_crawler_config", lambda: dataclasses.replace(real_load(), deliver_cd2_webhook_secret="hook-secret"))

    pool = _run(_setup())
    app = create_app()
    try:
        with TestClient(app) as client:
            client.app.state.crawler_db_pool = pool

            r = client.post(
                "/cd2/task",
                headers={"X-CD2-Token": "hook-secret"},
                json={
                    "task_id": "remote-301",
                    "status": "success",
                    "progress": 100,
                    "result_paths": ["/downloads/file.mkv"],
                },
            )
            assert r.status_code == 200
            body = r.json()
            assert body.get("success") is True
            payload = body.get("data", {})
            assert payload.get("status") == "UPDATED"
            assert payload.get("remote_status") == "success"
            assert payload.get("terminal") is True

            row = _run(
                pool.fetchone(
                    """
                    SELECT status, remote_status, remote_progress, finished_at
                    FROM crawler.crawler_delivery_tasks
                    WHERE id=$1
                    """,
                    "task-cd2-1",
                )
            )
            assert str(row.get("status")) == "success"
            assert str(row.get("remote_status")) == "success"
            assert int(row.get("remote_progress") or 0) == 100
            assert row.get("finished_at") is not None
    finally:
        _run(pool.close())
