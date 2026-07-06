from __future__ import annotations

import asyncio
import inspect
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NoReturn

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.external_metadata import ExternalMetadata, get_external_meta, get_external_meta_for_chain, refresh_external_meta, refresh_with_fallback
from services.crawler.external_metadata_config import ExternalMetadataConfig, InMemoryExternalMetadataRateLimiter
from services.crawler.external_metadata_registry import ProviderChainContext, chain_for_context, resolve_provider_category
from services.crawler.external_metadata_safety import sanitize_external_meta_error, sanitize_external_meta_url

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


def test_external_meta_failed_negative_cache_has_expires_at_and_blocks_until_expired(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "negative-cache.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        config = ExternalMetadataConfig(failure_cooldown_seconds=600)

        calls = 0

        async def failing_fetcher(_number: str, provider: str = "javdb") -> NoReturn:
            nonlocal calls
            calls += 1
            raise RuntimeError(f"{provider} timeout")

        failed = await refresh_external_meta(pool, "SSIS-001", failing_fetcher, now=NOW, config=config)

        assert failed["status"] == "failed"
        assert failed["errorMessage"] == "javdb timeout"
        assert failed["expiresAt"] == "2026-07-06T01:10:00Z"
        row = await pool.fetchone_optional(
            """
            SELECT fetched_at, expires_at, status
            FROM crawler.external_metadata_cache
            WHERE provider=$1 AND number=$2
            """,
            "javdb",
            "SSIS-001",
        )
        assert row["status"] == "failed"
        fetched_at = row["fetched_at"].astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        expires_at = row["expires_at"].astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        assert fetched_at == "2026-07-06T01:00:00Z"
        assert expires_at == "2026-07-06T01:10:00Z"

        async def success_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            nonlocal calls
            calls += 1
            return ExternalMetadata(number=number, provider=provider, title="重抓片名")

        cooled = await refresh_external_meta(
            pool,
            "SSIS-001",
            success_fetcher,
            now=NOW + timedelta(minutes=5),
            config=config,
            force=False,
        )
        assert cooled["status"] == "failed"
        assert cooled["errorMessage"] == "failure_cooldown"
        assert calls == 1

        refreshed = await refresh_external_meta(
            pool,
            "SSIS-001",
            success_fetcher,
            now=NOW + timedelta(minutes=11),
            config=config,
            force=False,
        )
        assert refreshed["status"] == "fresh"
        assert refreshed["title"] == "重抓片名"
        assert calls == 2
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_legacy_failed_without_expires_at_is_retryable(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "legacy-failed.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        await pool.execute(
            """
            INSERT INTO crawler.external_metadata_cache (
              provider, number, actors_json, tags_json, preview_urls_json, raw_json,
              status, error_message, last_failed_at, fetched_at, expires_at
            )
            VALUES ($1,$2,'[]','[]','[]','{}','failed',$3,$4,$4,NULL)
            """,
            "javdb",
            "SSIS-001",
            "legacy timeout",
            "2026-07-06T00:00:00Z",
        )
        calls = 0

        async def success_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            nonlocal calls
            calls += 1
            return ExternalMetadata(number=number, provider=provider, title="legacy 后重抓")

        meta = await refresh_external_meta(
            pool,
            "SSIS-001",
            success_fetcher,
            now=NOW,
            config=ExternalMetadataConfig(failure_cooldown_seconds=600),
            force=False,
        )

        assert calls == 1
        assert meta["status"] == "fresh"
        assert meta["title"] == "legacy 后重抓"
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_force_true_does_not_bypass_rate_limit(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "rate-limit.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        config = ExternalMetadataConfig(rate_limit_window_seconds=300, rate_limit_max_requests=1)
        limiter = InMemoryExternalMetadataRateLimiter(monotonic=lambda: 1000.0)

        async def first_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            return ExternalMetadata(number=number, provider=provider, title="第一次成功")

        first = await refresh_external_meta(pool, "SSIS-001", first_fetcher, now=NOW, config=config, rate_limiter=limiter)
        assert first["status"] == "fresh"

        calls = 0

        async def second_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            nonlocal calls
            calls += 1
            return ExternalMetadata(number=number, provider=provider, title="第二次不应请求")

        limited = await refresh_external_meta(
            pool,
            "SSIS-001",
            second_fetcher,
            now=NOW + timedelta(seconds=1),
            config=config,
            rate_limiter=limiter,
            force=True,
        )

        assert calls == 0
        assert limited["status"] == "fresh"
        assert limited["title"] == "第一次成功"
        assert limited["lastRefreshError"] == "rate_limited"
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_disabled_does_not_call_fetcher_or_write_failure(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "disabled.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        calls = 0

        async def fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            nonlocal calls
            calls += 1
            return ExternalMetadata(number=number, provider=provider, title="不应调用")

        meta = await refresh_external_meta(
            pool,
            "SSIS-001",
            fetcher,
            now=NOW,
            config=ExternalMetadataConfig(enabled=False),
            force=True,
        )
        row = await pool.fetchone_optional("SELECT * FROM crawler.external_metadata_cache WHERE provider=$1 AND number=$2", "javdb", "SSIS-001")

        assert calls == 0
        assert row is None
        assert meta["status"] == "failed"
        assert meta["errorMessage"] == "external_meta_disabled"
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_sanitizes_provider_urls_and_errors(tmp_path: Path) -> None:
    assert sanitize_external_meta_url(" javascript:alert(1)", "sampleVideoUrl") == ""
    assert sanitize_external_meta_url("data:text/html,boom", "providerUrl") == ""
    assert sanitize_external_meta_url("https://video.example/sample.mp4", "sampleVideoUrl") == "https://video.example/sample.mp4"
    sanitized = sanitize_external_meta_error("Authorization: Bearer secret-token\nCookie: sid=secret\ntoken=abc123 <html><body>big error</body></html>")
    assert "secret-token" not in sanitized
    assert "Cookie" not in sanitized
    assert "abc123" not in sanitized
    assert "<html>" not in sanitized

    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "sanitize-provider-output.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

        async def fetcher(number: str, provider: str = "javdb") -> dict[str, Any]:
            return {
                "number": number,
                "provider": provider,
                "title": "安全输出",
                "providerUrl": "javascript:alert(1)",
                "coverUrl": "https://img.example/cover.jpg",
                "previewUrls": ["data:text/html,boom", "https://img.example/1.jpg"],
                "sampleVideoUrl": "javascript:alert(1)",
            }

        meta = await refresh_external_meta(pool, "SSIS-001", fetcher, now=NOW, config=ExternalMetadataConfig())

        assert meta["providerUrl"] == ""
        assert meta["coverUrl"] == "https://img.example/cover.jpg"
        assert meta["previewUrls"] == ["https://img.example/1.jpg"]
        assert "sampleVideoUrl" not in meta
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_failure_write_cannot_overwrite_existing_success(tmp_path: Path) -> None:
    async def scenario() -> None:
        from services.crawler.external_metadata import _write_failure, _write_success

        pool = await create_sqlite_pool(str(tmp_path / "atomic-failure.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        await _write_success(
            pool,
            ExternalMetadata(number="SSIS-001", provider="javdb", title="并发成功"),
            fetched_at=NOW,
            expires_at=NOW + timedelta(hours=1),
        )

        await _write_failure(
            pool,
            number="SSIS-001",
            provider="javdb",
            error_message="timeout after stale read",
            failed_at=NOW + timedelta(seconds=1),
            failure_cooldown_seconds=600,
        )
        meta = await get_external_meta(pool, "SSIS-001", now=NOW + timedelta(seconds=2))

        assert meta["status"] == "fresh"
        assert meta["title"] == "并发成功"
        assert meta["lastRefreshError"] == "timeout after stale read"
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_internal_cleanup_signatures_do_not_keep_dead_parameters() -> None:
    from services.crawler.external_metadata import _config_or_default, _write_failure

    assert "preserve_success" not in inspect.signature(_write_failure).parameters
    assert "ttl_seconds" not in inspect.signature(_config_or_default).parameters


def test_provider_chain_context_category_matrix() -> None:
    config = ExternalMetadataConfig(default_provider="javdb", enabled_providers=("fc2", "javbus", "javdb"))

    fc2 = ProviderChainContext(number="FC2-PPV-1234567", title="")
    normal = ProviderChainContext(number="SSIS-001", title="SSIS-001 中文字幕")
    uncensored = ProviderChainContext(number="HEYZO-1234", section="无码中文字幕")
    uncensored_by_brand = ProviderChainContext(number="HEYZO-1234")
    amateur = ProviderChainContext(number="SIRO-1234", tags=("素人",))
    unknown = ProviderChainContext(number="", title="没有番号")

    assert resolve_provider_category(fc2) == "fc2"
    assert chain_for_context(fc2, config) == ("fc2", "javdb")
    assert resolve_provider_category(normal) == "normal"
    assert chain_for_context(normal, config) == ("javbus", "javdb")
    assert resolve_provider_category(uncensored) == "uncensored"
    assert chain_for_context(uncensored, config) == ("javdb",)
    assert resolve_provider_category(uncensored_by_brand) == "uncensored"
    assert chain_for_context(uncensored_by_brand, config) == ("javdb",)
    assert resolve_provider_category(amateur) == "amateur"
    assert chain_for_context(amateur, config) == ("javdb",)
    assert resolve_provider_category(unknown) == "unknown"
    assert chain_for_context(unknown, config) == ("javdb",)


def test_get_external_meta_for_chain_prefers_fresh_then_stale_then_failed(tmp_path: Path) -> None:
    async def scenario() -> None:
        from services.crawler.external_metadata import _write_failure, _write_success

        pool = await create_sqlite_pool(str(tmp_path / "chain-read.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        await _write_success(
            pool,
            ExternalMetadata(number="SSIS-001", provider="javbus", title="javbus stale"),
            fetched_at=NOW - timedelta(days=2),
            expires_at=NOW - timedelta(days=1),
        )
        await _write_success(
            pool,
            ExternalMetadata(number="SSIS-001", provider="javdb", title="javdb fresh"),
            fetched_at=NOW,
            expires_at=NOW + timedelta(days=1),
        )
        meta = await get_external_meta_for_chain(pool, "SSIS-001", ("javbus", "javdb"), now=NOW)
        assert meta["status"] == "fresh"
        assert meta["provider"] == "javdb"
        assert meta["title"] == "javdb fresh"

        await _write_failure(
            pool,
            number="SSIS-002",
            provider="javbus",
            error_message="not_found",
            failed_at=NOW,
            failure_cooldown_seconds=600,
        )
        failed = await get_external_meta_for_chain(pool, "SSIS-002", ("javbus", "javdb"), now=NOW)
        assert failed["status"] == "failed"
        assert failed["provider"] == "javbus"
        assert failed["errorMessage"] == "not_found"
        await pool.close()

    asyncio.run(scenario())


def test_refresh_with_fallback_returns_successful_provider_and_next_chain_read_uses_it(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "fallback-success.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        config = ExternalMetadataConfig(default_provider="javdb", enabled_providers=("javbus", "javdb"))
        calls: list[str] = []

        async def javbus_fetcher(_number: str, provider: str = "javbus") -> NoReturn:
            calls.append(provider)
            raise RuntimeError("javbus not found")

        async def javdb_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            calls.append(provider)
            return ExternalMetadata(number=number, provider=provider, title="javdb fallback")

        ctx = ProviderChainContext(number="SSIS-001", title="SSIS-001 中文字幕")
        meta = await refresh_with_fallback(
            pool,
            ctx,
            config,
            now=NOW,
            provider_fetchers={"javbus": javbus_fetcher, "javdb": javdb_fetcher},
        )
        read_back = await get_external_meta_for_chain(pool, "SSIS-001", ("javbus", "javdb"), now=NOW)

        assert calls == ["javbus", "javdb"]
        assert meta["status"] == "fresh"
        assert meta["provider"] == "javdb"
        assert meta["title"] == "javdb fallback"
        assert read_back["provider"] == "javdb"
        assert read_back["title"] == "javdb fallback"
        await pool.close()

    asyncio.run(scenario())


def test_refresh_with_fallback_rate_limited_first_provider_tries_next_provider(tmp_path: Path) -> None:
    class SelectiveLimiter:
        def __init__(self) -> None:
            self.recorded: list[str] = []

        def check_and_record(self, provider: str, *, window_seconds: int, max_requests: int) -> bool:
            del window_seconds, max_requests
            self.recorded.append(provider)
            return provider != "javbus"

    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "fallback-rate-limit.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        config = ExternalMetadataConfig(default_provider="javdb", enabled_providers=("javbus", "javdb"))
        limiter = SelectiveLimiter()
        calls: list[str] = []

        async def javbus_fetcher(_number: str, provider: str = "javbus") -> ExternalMetadata:
            calls.append(provider)
            return ExternalMetadata(number="SSIS-001", provider=provider, title="不应请求")

        async def javdb_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            calls.append(provider)
            return ExternalMetadata(number=number, provider=provider, title="rate limit fallback")

        meta = await refresh_with_fallback(
            pool,
            ProviderChainContext(number="SSIS-001", title="SSIS-001 中文字幕"),
            config,
            now=NOW,
            rate_limiter=limiter,
            provider_fetchers={"javbus": javbus_fetcher, "javdb": javdb_fetcher},
        )

        assert limiter.recorded == ["javbus", "javdb"]
        assert calls == ["javdb"]
        assert meta["status"] == "fresh"
        assert meta["provider"] == "javdb"
        assert meta["title"] == "rate limit fallback"
        await pool.close()

    asyncio.run(scenario())


def test_refresh_with_fallback_requested_provider_does_not_try_chain(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "fallback-requested.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        config = ExternalMetadataConfig(default_provider="javdb", enabled_providers=("javbus", "javdb"))
        calls: list[str] = []

        async def javbus_fetcher(_number: str, provider: str = "javbus") -> NoReturn:
            calls.append(provider)
            raise RuntimeError("javbus failed")

        async def javdb_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            calls.append(provider)
            return ExternalMetadata(number=number, provider=provider, title="不应 fallback")

        meta = await refresh_with_fallback(
            pool,
            ProviderChainContext(number="SSIS-001", title="SSIS-001 中文字幕"),
            config,
            requested_provider="javbus",
            now=NOW,
            provider_fetchers={"javbus": javbus_fetcher, "javdb": javdb_fetcher},
        )

        assert calls == ["javbus"]
        assert meta["status"] == "failed"
        assert meta["provider"] == "javbus"
        await pool.close()

    asyncio.run(scenario())
