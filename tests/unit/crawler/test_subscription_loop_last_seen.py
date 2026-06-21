from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from crawler.subscriptions import loop, scans

DDL = Path("crawler/db/ddl_sqlite.sql")


def test_emit_delivery_tasks_advances_last_seen_across_all_grouped_items(monkeypatch) -> None:
    async def scenario() -> None:
        enqueued: list[dict[str, Any]] = []

        async def fake_enqueue_delivery_for_article(pool: object, **kwargs: Any) -> bool:
            enqueued.append(kwargs)
            return True

        monkeypatch.setattr(loop, "enqueue_delivery_for_article", fake_enqueue_delivery_for_article)
        last_seen = datetime(2026, 1, 1, tzinfo=UTC)
        newest_low_score = datetime(2026, 1, 10, tzinfo=UTC)
        prepared_rule = {
            "last_seen": last_seen,
            "sub_id": "sub-1",
            "targets": ["115"],
            "save_paths": {"115": "/save"},
            "save_path": "",
            "notify_enabled": True,
        }

        created, duplicated, max_seen = await loop.emit_delivery_tasks(
            object(),
            scan_id="scan-1",
            prepared_rule=prepared_rule,
            grouped_items={
                "group-1": [
                    ({"id": "a1", "title": "A 1", "magnet": "m1", "updated_at": datetime(2026, 1, 2, tzinfo=UTC)}, 99.0),
                    ({"id": "a2", "title": "A 2", "magnet": "m2", "updated_at": datetime(2026, 1, 3, tzinfo=UTC)}, 98.0),
                    ({"id": "a3", "title": "A 3", "magnet": "m3", "updated_at": datetime(2026, 1, 4, tzinfo=UTC)}, 97.0),
                    ({"id": "a4", "title": "A 4", "magnet": "m4", "updated_at": newest_low_score}, 1.0),
                ]
            },
            deliver_notify_enabled_global=True,
        )

        assert (created, duplicated) == (1, 0)
        assert [candidate["article_id"] for candidate in enqueued[0]["meta"]["candidates"]] == ["a1", "a2", "a3"]
        assert max_seen == newest_low_score

    asyncio.run(scenario())


def test_load_global_notify_switch_parses_string_false(monkeypatch) -> None:
    monkeypatch.setattr(
        loop.crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(deliver_notify_enabled="false"),
    )

    assert loop._load_global_notify_switch() is False


def test_apply_rule_filters_parses_notify_enabled_false_string() -> None:
    prepared = loop.apply_rule_filters(
        {
            "id": "sub-1",
            "sub_type": "rule",
            "rule": {"sources": ["x1080x"], "sections_by_source": {}, "keywords": []},
            "notify_enabled": "false",
        },
        scan_id="scan-1",
    )

    assert prepared is not None
    assert prepared["notify_enabled"] is False


def test_subscription_scan_json_fields_round_trip_as_dicts(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)

        scan_id = await scans.create_scan(pool, trigger="manual")
        await scans.finish_scan(pool, scan_id=scan_id, status="success", summary={"tasks_created": 1})
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks (
              id, scan_id, article_id, deliver_to, magnet, save_path, status, meta
            ) VALUES (
              'task-1', $1::uuid, 1, 'cd2', 'magnet:?xt=urn:btih:abcdefabcdefabcdefabcdefabcdefabcdefabcd',
              '/downloads', 'pending', $2::jsonb
            )
            """,
            scan_id,
            {"candidate_index": 0, "candidates": [{"article_id": "1"}]},
        )

        scan = await scans.get_scan(pool, scan_id=scan_id)
        listed = await scans.list_scans(pool)
        tasks = await scans.list_scan_tasks(pool, scan_id=scan_id)

        assert scan is not None
        assert scan["summary"] == {"tasks_created": 1}
        assert listed[0]["summary"] == {"tasks_created": 1}
        assert tasks[0]["meta"] == {"candidate_index": 0, "candidates": [{"article_id": "1"}]}
        await pool.close()

    asyncio.run(scenario())
