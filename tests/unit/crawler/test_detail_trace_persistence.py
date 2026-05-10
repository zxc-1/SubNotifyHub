"""Task 5 covers trace persistence plumbing only.

Plugin-internal attempt recording before plugin exceptions is intentionally
covered by Task 7; these tests verify the shared collector/finalizer plumbing.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from crawler.models.types import Candidate, CrawlJob, Item
from crawler.pipeline.detail_trace import DetailFetchTrace, DetailTraceCollector, persist_detail_trace, record_detail_fetch_attempt
from crawler.pipeline.job_finalize_flow import finalize_detail_job_failure
from crawler.pipeline.job_prepare_flow import DetailJobContext

DDL = Path("crawler/db/ddl_sqlite.sql")


def test_persist_detail_trace_writes_attempt_rows_only(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        collector = DetailTraceCollector()
        collector.record(
            DetailFetchTrace(
                source="x1080x",
                external_id="1030288",
                detail_url="https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288",
                step="archive",
                fetch_url="https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid=1030288",
                success=False,
                page_state="transport_error",
                status=None,
                html_len=0,
                magnet_count=0,
                magnet_preview="",
                error="transport_error",
                fetch_meta={"blocker": "transport_error", "success": False},
            )
        )

        await persist_detail_trace(
            pool,
            job=CrawlJob(id="job-1", queue="http", source="x1080x", kind="detail", params={}, run_id="run-1"),
            candidate=Candidate(external_id="1030288", detail_url="https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288"),
            collector=collector,
        )

        rows = await pool.fetchall(
            """
            SELECT run_id, job_id, source, external_id, detail_url, step, html_len, magnet_count, page_state, error
            FROM crawler.detail_fetch_attempts
            """
        )
        assert rows == [
            {
                "run_id": "run-1",
                "job_id": "job-1",
                "source": "x1080x",
                "external_id": "1030288",
                "detail_url": "https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288",
                "step": "archive",
                "html_len": 0,
                "magnet_count": 0,
                "page_state": "transport_error",
                "error": "transport_error",
            }
        ]
        await pool.close()

    asyncio.run(scenario())


def test_record_detail_fetch_attempt_parses_string_false_success() -> None:
    ctx: dict[str, object] = {}

    record_detail_fetch_attempt(
        ctx,
        source="demo",
        external_id="100",
        detail_url="https://detail/100",
        step="detail",
        fetch_url="https://detail/100",
        html="<html>login</html>",
        magnets=None,
        fetch_meta={"success": "false", "status": "403", "blocker": "login"},
    )

    collector = ctx["detail_trace_collector"]
    assert isinstance(collector, DetailTraceCollector)
    attempts = collector.attempts()
    assert len(attempts) == 1
    assert attempts[0].success is False
    assert attempts[0].status == 403
    assert attempts[0].page_state == "login"


def test_finalize_detail_job_failure_persists_discovered_raw_attempts_and_item_raw_when_item_exists(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)

        collector = DetailTraceCollector()
        collector.record(
            DetailFetchTrace(
                source="demo",
                external_id="100",
                detail_url="https://detail/100",
                step="detail",
                fetch_url="https://detail/100",
                success=True,
                page_state="ready",
                status=200,
                html_len=321,
                magnet_count=2,
                magnet_preview="magnet:?xt=urn:btih:test",
                error="",
                fetch_meta={"status": 200, "success": True},
            )
        )
        context = DetailJobContext(
            pool=pool,
            job=CrawlJob(id="job-fail-1", queue="browser", source="demo", kind="detail", params={}, run_id="run-fail-1"),
            ctx={},
            plugin=object(),
            params={},
            candidate=Candidate(external_id="100", detail_url="https://detail/100", meta={"section": "分类"}),
            plugin_ctx={"detail_trace_collector": collector},
            discovered_key="detail-key-100",
            candidate_meta={"section": "分类", "raw": {"hidden": True}},
            fetch_meta_candidate={"session_id": "candidate-session"},
            title="标题",
            publish_date=None,
            website="demo",
            detail_trace_collector=collector,
        )
        item = Item(
            source="demo",
            external_id="100",
            title="标题",
            raw={"fetch_meta": {"session_id": "materialized-session"}, "body": "ok"},
        )

        await finalize_detail_job_failure(context, RuntimeError("persist boom"), item=item)

        trace_rows = await pool.fetchall(
            "SELECT run_id, job_id, source, step, html_len, magnet_count FROM crawler.detail_fetch_attempts"
        )
        assert trace_rows == [
            {
                "run_id": "run-fail-1",
                "job_id": "job-fail-1",
                "source": "demo",
                "step": "detail",
                "html_len": 321,
                "magnet_count": 2,
            }
        ]

        discovered = await pool.fetchone("SELECT status, last_error, raw FROM crawler.discovered_items WHERE key=$1", "detail-key-100")
        raw = json.loads(str(discovered["raw"]))
        assert discovered["status"] == "failed"
        assert discovered["last_error"] == "persist boom"
        assert raw["source"] == "demo"
        assert raw["candidate_meta"] == {"section": "分类"}
        assert raw["fetch_meta"] == {"session_id": "candidate-session"}
        assert raw["detail_fetch_attempts"] == [
            {
                "source": "demo",
                "external_id": "100",
                "detail_url": "https://detail/100",
                "step": "detail",
                "fetch_url": "https://detail/100",
                "success": True,
                "page_state": "ready",
                "status": 200,
                "html_len": 321,
                "magnet_count": 2,
                "magnet_preview": "magnet:?xt=urn:btih:test",
                "error": "",
                "fetch_meta": {"status": 200, "success": True},
            }
        ]
        assert raw["item_raw"] == {"fetch_meta": {"session_id": "materialized-session"}, "body": "ok"}
        await pool.close()

    asyncio.run(scenario())
