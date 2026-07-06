from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.candidate_ranker import rank_candidates_for_delivery


class FakeRankPool:
    def __init__(self, requested: dict[str, Any], candidates: list[dict[str, Any]]) -> None:
        self.requested = requested
        self.candidates = candidates
        self.queries: list[tuple[str, tuple[Any, ...]]] = []

    async def fetchone_optional(self, query: str, *args: Any) -> dict[str, Any] | None:
        self.queries.append((query, args))
        return self.requested

    async def fetchall(self, query: str, *args: Any) -> list[dict[str, Any]]:
        self.queries.append((query, args))
        return self.candidates


def run_rank(pool: FakeRankPool):
    return asyncio.run(rank_candidates_for_delivery(pool, pool.requested["id"]))


def test_same_number_1080p_subtitle_beats_720p() -> None:
    pool = FakeRankPool(
        requested={"id": 1, "title": "SSIS-001 720p", "number": "SSIS-001"},
        candidates=[
            {
                "id": 1,
                "title": "SSIS-001 720p",
                "number": "SSIS-001",
                "magnet": "magnet:?xt=urn:btih:111",
                "source": "sht",
                "section": "高清中文字幕",
                "size": 700,
                "emby": 0,
                "last_task_status": None,
            },
            {
                "id": 2,
                "title": "SSIS-001 中文字幕 1080p",
                "number": "SSIS-001",
                "magnet": "magnet:?xt=urn:btih:222",
                "source": "sht",
                "section": "高清中文字幕",
                "size": 2048,
                "emby": 0,
                "last_task_status": None,
            },
        ],
    )

    ranking = run_rank(pool)

    assert ranking.group_key == "n:ssis-001"
    assert ranking.best is not None
    assert ranking.best.article_id == "2"
    assert ranking.candidates[0].article_id == "2"
    assert {"1080p", "subtitle"}.issubset(set(ranking.best.reasons))


def test_emby_candidate_is_penalized_when_non_emby_magnet_exists() -> None:
    pool = FakeRankPool(
        requested={"id": 1, "title": "ABP-123 4K", "number": "ABP-123"},
        candidates=[
            {
                "id": 1,
                "title": "ABP-123 4K 中文字幕",
                "number": "ABP-123",
                "magnet": "magnet:?xt=urn:btih:111",
                "source": "sht",
                "section": "4K",
                "size": 4096,
                "emby": 1,
                "last_task_status": None,
            },
            {
                "id": 2,
                "title": "ABP-123 1080p",
                "number": "ABP-123",
                "magnet": "magnet:?xt=urn:btih:222",
                "source": "sht",
                "section": "高清",
                "size": 2048,
                "emby": 0,
                "last_task_status": None,
            },
        ],
    )

    ranking = run_rank(pool)

    assert ranking.best is not None
    assert ranking.best.article_id == "2"
    emby = next(candidate for candidate in ranking.candidates if candidate.article_id == "1")
    assert emby.emby is True
    assert "emby" in emby.reasons


def test_only_emby_candidate_can_still_be_best() -> None:
    pool = FakeRankPool(
        requested={"id": 1, "title": "ABP-123 1080p", "number": "ABP-123"},
        candidates=[
            {
                "id": 1,
                "title": "ABP-123 1080p",
                "number": "ABP-123",
                "magnet": "magnet:?xt=urn:btih:111",
                "source": "sht",
                "section": "高清",
                "size": 2048,
                "emby": 1,
                "last_task_status": None,
            }
        ],
    )

    ranking = run_rank(pool)

    assert ranking.best is not None
    assert ranking.best.article_id == "1"
    assert ranking.best.emby is True


def test_clean_candidate_preferred_over_existing_delivery_status() -> None:
    pool = FakeRankPool(
        requested={"id": 1, "title": "SSIS-001 1080p", "number": "SSIS-001"},
        candidates=[
            {
                "id": 1,
                "title": "SSIS-001 4K 中文字幕",
                "number": "SSIS-001",
                "magnet": "magnet:?xt=urn:btih:111",
                "source": "sht",
                "section": "4K",
                "size": 4096,
                "emby": 0,
                "last_task_status": "pending",
            },
            {
                "id": 2,
                "title": "SSIS-001 1080p",
                "number": "SSIS-001",
                "magnet": "magnet:?xt=urn:btih:222",
                "source": "sht",
                "section": "高清",
                "size": 2048,
                "emby": 0,
                "last_task_status": None,
            },
        ],
    )

    ranking = run_rank(pool)

    assert ranking.best is not None
    assert ranking.best.article_id == "2"
    submitted = next(candidate for candidate in ranking.candidates if candidate.article_id == "1")
    assert submitted.status == "pending"
    assert "delivery_status:pending" in submitted.reasons
    assert ranking.best.to_meta()["article_id"] == "2"


def test_non_emby_candidate_outside_sql_limit_still_becomes_best(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "rank-limit.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        for article_id in range(1, 14):
            await pool.execute(
                """
                INSERT INTO public.article
                  (id, tid, source, title, publish_date, magnet, preview_images, detail_url, size, section, number)
                VALUES ($1,$2,'sht',$3,'2026-07-05',$4,'[]',$5,2048,'高清','SSIS-999')
                """,
                article_id,
                1000 + article_id,
                f"SSIS-999 {article_id} 1080p",
                f"magnet:?xt=urn:btih:{article_id:040d}",
                f"https://example.test/t/{article_id}",
            )
            await pool.execute(
                "INSERT INTO public.article_flags (article_id, emby) VALUES ($1,$2)",
                article_id,
                0 if article_id == 1 else 1,
            )

        ranking = await rank_candidates_for_delivery(pool, 13, limit=12)

        assert ranking.best is not None
        assert ranking.best.article_id == "1"
        assert ranking.best.emby is False
        assert ranking.candidates[0].article_id == "1"
        await pool.close()

    asyncio.run(scenario())


def test_no_number_short_title_does_not_select_unrelated_candidate(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "rank-no-number.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        await pool.execute(
            """
            INSERT INTO public.article
              (id, tid, source, title, publish_date, magnet, preview_images, detail_url, size, section, number)
            VALUES (1,1001,'sht','HD','2026-07-05','','[]','https://example.test/t/1',0,'','')
            """,
        )
        await pool.execute(
            """
            INSERT INTO public.article
              (id, tid, source, title, publish_date, magnet, preview_images, detail_url, size, section, number)
            VALUES (
              2,1002,'sht','UNRELATED-999 4K 中文字幕','2026-07-05',
              'magnet:?xt=urn:btih:222','[]','https://example.test/t/2',4096,'高清','UNRELATED-999'
            )
            """,
        )

        ranking = await rank_candidates_for_delivery(pool, 1, limit=12)

        assert ranking.best is None
        assert ranking.candidates == []
        await pool.close()

    asyncio.run(scenario())
