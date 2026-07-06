from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import NoReturn

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.external_metadata import ExternalMetadata, get_external_meta, refresh_external_meta

NOW = datetime(2026, 7, 6, 1, 0, 0, tzinfo=timezone.utc)


def test_external_meta_missing_returns_missing_status(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "missing.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

        meta = await get_external_meta(pool, "SSIS-001", now=NOW)

        assert meta["status"] == "missing"
        assert meta["provider"] == "javdb"
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_success_unexpired_is_fresh_and_expired_is_stale(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "fresh-stale.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

        async def fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            return ExternalMetadata(
                number=number,
                provider=provider,
                title="片名",
                studio="片商",
                actors=["演员A"],
                tags=["高清"],
                summary="剧情简介",
                rating=8.6,
            )

        fresh = await refresh_external_meta(pool, "SSIS-001", fetcher, now=NOW, ttl_seconds=3600)
        assert fresh["status"] == "fresh"
        assert fresh["title"] == "片名"
        assert fresh["actors"] == ["演员A"]
        assert fresh["summary"] == "剧情简介"
        assert fresh["rating"] == 8.6
        assert isinstance(fresh["rating"], float)

        stale = await get_external_meta(pool, "SSIS-001", now=datetime(2026, 7, 7, 1, 0, 0, tzinfo=timezone.utc))
        assert stale["status"] == "stale"
        assert stale["studio"] == "片商"
        assert stale["summary"] == "剧情简介"
        assert stale["rating"] == 8.6
        assert isinstance(stale["rating"], float)
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_failure_without_old_success_returns_failed(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "failed.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

        async def failing_fetcher(_number: str, provider: str = "javdb") -> NoReturn:
            raise RuntimeError(f"{provider} timeout")

        meta = await refresh_external_meta(pool, "SSIS-001", failing_fetcher, now=NOW)

        assert meta["status"] == "failed"
        assert meta["errorMessage"] == "javdb timeout"
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_failure_preserves_old_success_and_sets_last_refresh_error(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "old-success.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

        async def fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            return ExternalMetadata(number=number, provider=provider, title="旧片名", studio="旧片商")

        await refresh_external_meta(pool, "SSIS-001", fetcher, now=NOW, ttl_seconds=3600)

        async def failing_fetcher(_number: str, provider: str = "javdb") -> NoReturn:
            raise RuntimeError(f"{provider} timeout")

        meta = await refresh_external_meta(pool, "SSIS-001", failing_fetcher, now=NOW, force=True)

        assert meta["status"] == "fresh"
        assert meta["title"] == "旧片名"
        assert meta["studio"] == "旧片商"
        assert meta["lastRefreshError"] == "javdb timeout"
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_failure_preserves_stale_success_and_sets_last_refresh_error(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "old-stale-success.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

        async def fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            return ExternalMetadata(number=number, provider=provider, title="过期片名")

        await refresh_external_meta(pool, "SSIS-001", fetcher, now=NOW, ttl_seconds=1)

        async def failing_fetcher(_number: str, provider: str = "javdb") -> NoReturn:
            raise RuntimeError(f"{provider} timeout")

        meta = await refresh_external_meta(
            pool,
            "SSIS-001",
            failing_fetcher,
            now=datetime(2026, 7, 6, 1, 0, 2, tzinfo=timezone.utc),
            force=True,
        )

        assert meta["status"] == "stale"
        assert meta["title"] == "过期片名"
        assert meta["lastRefreshError"] == "javdb timeout"
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_force_false_uses_fresh_cache_without_calling_provider(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "force-false-fresh.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

        async def fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            return ExternalMetadata(number=number, provider=provider, title="缓存片名")

        await refresh_external_meta(pool, "SSIS-001", fetcher, now=NOW, ttl_seconds=3600)

        calls = 0

        async def failing_fetcher(_number: str, provider: str = "javdb") -> NoReturn:
            nonlocal calls
            calls += 1
            raise RuntimeError(f"{provider} timeout")

        meta = await refresh_external_meta(pool, "SSIS-001", failing_fetcher, now=NOW, force=False)

        assert calls == 0
        assert meta["status"] == "fresh"
        assert meta["title"] == "缓存片名"
        assert meta["lastRefreshError"] == ""
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_provider_key_is_normalized_to_lowercase(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "provider-case.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

        async def fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            return ExternalMetadata(number=number, provider=provider, title="大小写片名")

        refreshed = await refresh_external_meta(pool, "SSIS-001", fetcher, provider="JAVDB", now=NOW, ttl_seconds=3600)
        read_back = await get_external_meta(pool, "SSIS-001", provider="javdb", now=NOW)

        assert refreshed["provider"] == "javdb"
        assert read_back["status"] == "fresh"
        assert read_back["title"] == "大小写片名"
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_refresh_uses_requested_number_as_cache_key(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "provider-number-format.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

        async def fetcher(_number: str, provider: str = "javdb") -> ExternalMetadata:
            return ExternalMetadata(number="SSIS001", provider=provider, title="不同格式番号")

        refreshed = await refresh_external_meta(pool, "SSIS-001", fetcher, now=NOW, ttl_seconds=3600)
        read_back = await get_external_meta(pool, "SSIS-001", now=NOW)

        assert refreshed["status"] == "fresh"
        assert refreshed["title"] == "不同格式番号"
        assert read_back["status"] == "fresh"
        assert read_back["title"] == "不同格式番号"
        await pool.close()

    asyncio.run(scenario())
