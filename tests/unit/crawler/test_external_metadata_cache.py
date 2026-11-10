from __future__ import annotations

import asyncio
import inspect
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NoReturn

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.external_metadata import ExternalMetadata, get_external_meta, get_external_meta_for_chain, refresh_external_meta, refresh_with_fallback
from services.crawler.external_metadata_config import (
    DEFAULT_EXTERNAL_METADATA_ENABLED_PROVIDERS,
    ExternalMetadataConfig,
    InMemoryExternalMetadataRateLimiter,
    external_metadata_config_from_storage,
)
from services.crawler.external_metadata_registry import (
    ProviderChainContext,
    chain_for_context,
    registered_provider_names,
    resolve_provider_category,
)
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
                runtime="171分鐘",
                director="导演A",
                studio="片商",
                label="发行商A",
                series="系列A",
                actors=["演员A"],
                tags=["高清"],
                summary="剧情简介",
                rating=8.6,
            )

        fresh = await refresh_external_meta(pool, "SSIS-001", fetcher, now=NOW, ttl_seconds=3600)
        assert fresh["status"] == "fresh"
        assert fresh["title"] == "片名"
        assert fresh["runtime"] == "171分鐘"
        assert fresh["director"] == "导演A"
        assert fresh["actors"] == ["演员A"]
        assert fresh["label"] == "发行商A"
        assert fresh["series"] == "系列A"
        assert fresh["summary"] == "剧情简介"
        assert fresh["rating"] == 8.6
        assert isinstance(fresh["rating"], float)

        stale = await get_external_meta(pool, "SSIS-001", now=datetime(2026, 7, 7, 1, 0, 0, tzinfo=timezone.utc))
        assert stale["status"] == "stale"
        assert stale["studio"] == "片商"
        assert stale["runtime"] == "171分鐘"
        assert stale["director"] == "导演A"
        assert stale["label"] == "发行商A"
        assert stale["series"] == "系列A"
        assert stale["summary"] == "剧情简介"
        assert stale["rating"] == 8.6
        assert isinstance(stale["rating"], float)
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_rejects_provider_url_only_fc2_response(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "fc2-provider-url-only.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

        async def fetcher(number: str, provider: str = "fc2") -> ExternalMetadata:
            return ExternalMetadata(
                number=number,
                provider=provider,
                provider_url="https://adult.contents.fc2.com/article/4886228/",
            )

        meta = await refresh_external_meta(pool, "FC2-PPV-4886228", fetcher, provider="fc2", now=NOW, force=True)

        assert meta["status"] == "failed"
        assert meta["provider"] == "fc2"
        assert meta["errorMessage"] == "not_found"
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_ignores_cached_provider_url_only_success(tmp_path: Path) -> None:
    async def scenario() -> None:
        from services.crawler.external_metadata import _write_success

        pool = await create_sqlite_pool(str(tmp_path / "cached-fc2-provider-url-only.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        await _write_success(
            pool,
            ExternalMetadata(
                number="FC2-PPV-4886228",
                provider="fc2",
                provider_url="https://adult.contents.fc2.com/article/4886228/",
            ),
            fetched_at=NOW,
            expires_at=NOW + timedelta(days=1),
        )

        cached = await get_external_meta_for_chain(pool, "FC2-PPV-4886228", ("fc2", "javdb"), now=NOW)

        assert cached["status"] == "missing"
        assert cached["provider"] == "fc2"
        assert cached["providerUrl"] == ""
        await pool.close()

    asyncio.run(scenario())


def test_external_meta_drops_non_image_links_cached_by_the_old_javdb_parser(tmp_path: Path) -> None:
    # 旧解析把「相关影片」的 /v/xxx 和未登录的 /login 也存成了预览图；这些行过期前一直按旧数据显示，读取时按现行规则再筛一遍
    async def scenario() -> None:
        from services.crawler.external_metadata import _write_success

        pool = await create_sqlite_pool(str(tmp_path / "javdb-old-previews.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        samples = ["https://c0.jdbstatic.com/samples/ab/sample_0.jpg", "https://c0.jdbstatic.com/samples/ab/sample_1.webp"]
        await _write_success(
            pool,
            ExternalMetadata(
                number="SSIS-001",
                provider="javdb",
                provider_url="https://javdb.com/v/abcde",
                title="片名",
                preview_urls=[samples[0], "https://javdb.com/v/zzzzz", "https://javdb.com/login", samples[1]],
            ),
            fetched_at=NOW - timedelta(days=90),
            expires_at=NOW - timedelta(days=60),
        )

        cached = await get_external_meta_for_chain(pool, "SSIS-001", ("javdb",), now=NOW)

        assert cached["status"] == "stale"
        assert cached["previewUrls"] == samples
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
    assert (
        sanitize_external_meta_error(
            "Client error '403 Forbidden' for url 'https://javdb.com/search?q=420STH-122&f=all' "
            "For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/403"
        )
        == "provider_blocked"
    )
    assert sanitize_external_meta_error("Client error '404 Not Found' for url 'https://www.javbus.com/420STH-122'") == "not_found"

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
    # unknown 类目优先走无盾的 javbus，再回落 javdb（javdb 站点有 Cloudflare 盾常 403）。
    assert chain_for_context(unknown, config) == ("javbus", "javdb")


def test_chain_for_numeric_prefix_number_falls_back_to_javbus() -> None:
    # 336KNB-409 这类数字前缀番号（MGS/素人）不匹配 normal 正则 → unknown，
    # 但 MGS/KANBi 数据在 javbus 缺失、javdb 常 403，必须先走 avwiki。
    config = ExternalMetadataConfig(default_provider="javdb", enabled_providers=("avwiki", "fc2", "javbus", "javdb"))
    ctx = ProviderChainContext(number="336KNB-409", title="336KNB-409 【旦那はもはや空気】")

    assert resolve_provider_category(ctx) == "unknown"
    chain = chain_for_context(ctx, config)
    assert chain[0] == "avwiki"
    assert "javbus" in chain
    assert "javdb" in chain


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


def test_refresh_with_fallback_force_false_uses_later_fresh_chain_cache_without_calling_earlier_provider(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "fallback-chain-fresh-cache.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        config = ExternalMetadataConfig(default_provider="javdb", enabled_providers=("javbus", "javdb"), ttl_seconds=3600)

        async def seed_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            return ExternalMetadata(number=number, provider=provider, title="JavDB 缓存片名", studio="JavDB 片商")

        seeded = await refresh_external_meta(pool, "SSIS-001", seed_fetcher, provider="javdb", now=NOW, config=config)
        assert seeded["status"] == "fresh"

        javbus_calls = 0

        async def javbus_fetcher(_number: str, provider: str = "javbus") -> NoReturn:
            nonlocal javbus_calls
            javbus_calls += 1
            raise RuntimeError(f"{provider} should not be called when chain has clean fresh cache")

        async def javdb_fetcher(_number: str, provider: str = "javdb") -> NoReturn:
            raise RuntimeError(f"{provider} fetcher should not be called for fresh cache")

        meta = await refresh_with_fallback(
            pool,
            ProviderChainContext(number="SSIS-001", title="SSIS-001 中文字幕"),
            config,
            force=False,
            now=NOW,
            provider_fetchers={"javbus": javbus_fetcher, "javdb": javdb_fetcher},
        )

        assert javbus_calls == 0
        assert meta["status"] == "fresh"
        assert meta["provider"] == "javdb"
        assert meta["title"] == "JavDB 缓存片名"
        assert meta["lastRefreshError"] == ""
        await pool.close()

    asyncio.run(scenario())


def test_refresh_with_fallback_force_false_reports_disabled_for_fresh_chain_cache(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "fallback-chain-disabled-cache.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        enabled_config = ExternalMetadataConfig(default_provider="javdb", enabled_providers=("javbus", "javdb"), ttl_seconds=3600)

        async def seed_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            return ExternalMetadata(number=number, provider=provider, title="JavDB 缓存片名")

        seeded = await refresh_external_meta(pool, "SSIS-001", seed_fetcher, provider="javdb", now=NOW, config=enabled_config)
        assert seeded["status"] == "fresh"

        async def fetcher(_number: str, provider: str = "javbus") -> NoReturn:
            raise RuntimeError(f"{provider} should not be called when external metadata is disabled")

        disabled_config = ExternalMetadataConfig(
            enabled=False,
            default_provider="javdb",
            enabled_providers=("javbus", "javdb"),
            ttl_seconds=3600,
        )
        meta = await refresh_with_fallback(
            pool,
            ProviderChainContext(number="SSIS-001", title="SSIS-001 中文字幕"),
            disabled_config,
            force=False,
            now=NOW,
            provider_fetchers={"javbus": fetcher, "javdb": fetcher},
        )

        assert meta["status"] == "fresh"
        assert meta["provider"] == "javdb"
        assert meta["title"] == "JavDB 缓存片名"
        assert meta["lastRefreshError"] == "external_meta_disabled"
        await pool.close()

    asyncio.run(scenario())


def test_refresh_with_fallback_force_false_refreshes_stale_chain_cache(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "fallback-chain-stale-cache.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        config = ExternalMetadataConfig(default_provider="javdb", enabled_providers=("javbus", "javdb"), ttl_seconds=1)

        async def seed_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            return ExternalMetadata(number=number, provider=provider, title="JavDB 过期片名")

        seeded = await refresh_external_meta(pool, "SSIS-001", seed_fetcher, provider="javdb", now=NOW, config=config)
        assert seeded["status"] == "fresh"
        stale_now = NOW + timedelta(seconds=config.ttl_seconds + 1)
        assert (await get_external_meta_for_chain(pool, "SSIS-001", ("javbus", "javdb"), now=stale_now))["status"] == "stale"
        calls: list[str] = []

        async def javbus_fetcher(_number: str, provider: str = "javbus") -> NoReturn:
            calls.append(provider)
            raise RuntimeError("javbus not found")

        async def javdb_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            calls.append(provider)
            return ExternalMetadata(number=number, provider=provider, title="JavDB 刷新片名")

        meta = await refresh_with_fallback(
            pool,
            ProviderChainContext(number="SSIS-001", title="SSIS-001 中文字幕"),
            config,
            force=False,
            now=stale_now,
            provider_fetchers={"javbus": javbus_fetcher, "javdb": javdb_fetcher},
        )

        assert calls == ["javbus", "javdb"]
        assert meta["status"] == "fresh"
        assert meta["provider"] == "javdb"
        assert meta["title"] == "JavDB 刷新片名"
        await pool.close()

    asyncio.run(scenario())


def test_refresh_with_fallback_skips_javbus_age_verification_page(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "fallback-weak-success.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        config = ExternalMetadataConfig(default_provider="javdb", enabled_providers=("javbus", "javdb"))
        calls: list[str] = []

        async def javbus_fetcher(number: str, provider: str = "javbus") -> ExternalMetadata:
            calls.append(provider)
            return ExternalMetadata(
                number=number,
                provider=provider,
                provider_url=f"https://www.javbus.com/doc/driver-verify?referer=https%3A%2F%2Fwww.javbus.com%2F{number}",
                title="Age Verification JavBus - JavBus",
            )

        async def javdb_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            calls.append(provider)
            return ExternalMetadata(number=number, provider=provider, title="javdb fallback", studio="fallback studio")

        meta = await refresh_with_fallback(
            pool,
            ProviderChainContext(number="SIRO-5646", title="SIRO-5646"),
            config,
            now=NOW,
            provider_fetchers={"javbus": javbus_fetcher, "javdb": javdb_fetcher},
        )
        read_back = await get_external_meta_for_chain(pool, "SIRO-5646", ("javbus", "javdb"), now=NOW)

        assert calls == ["javbus", "javdb"]
        assert meta["status"] == "fresh"
        assert meta["provider"] == "javdb"
        assert meta["studio"] == "fallback studio"
        assert read_back["provider"] == "javdb"
        await pool.close()

    asyncio.run(scenario())


def test_refresh_with_fallback_skips_cached_javbus_age_verification_page(tmp_path: Path) -> None:
    async def scenario() -> None:
        from services.crawler.external_metadata import _write_success

        pool = await create_sqlite_pool(str(tmp_path / "fallback-cached-block-page.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        config = ExternalMetadataConfig(default_provider="javdb", enabled_providers=("javbus", "javdb"))
        await _write_success(
            pool,
            ExternalMetadata(
                number="SIRO-5646",
                provider="javbus",
                provider_url="https://www.javbus.com/doc/driver-verify?referer=https%3A%2F%2Fwww.javbus.com%2FSIRO-5646",
                title="Age Verification JavBus - JavBus",
            ),
            fetched_at=NOW,
            expires_at=NOW + timedelta(days=1),
        )
        calls: list[str] = []

        async def javbus_fetcher(number: str, provider: str = "javbus") -> ExternalMetadata:
            calls.append(provider)
            return ExternalMetadata(
                number=number,
                provider=provider,
                provider_url=f"https://www.javbus.com/doc/driver-verify?referer=https%3A%2F%2Fwww.javbus.com%2F{number}",
                title="Age Verification JavBus - JavBus",
            )

        async def javdb_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            calls.append(provider)
            return ExternalMetadata(number=number, provider=provider, title="javdb fallback", studio="fallback studio")

        meta = await refresh_with_fallback(
            pool,
            ProviderChainContext(number="SIRO-5646", title="SIRO-5646"),
            config,
            now=NOW,
            provider_fetchers={"javbus": javbus_fetcher, "javdb": javdb_fetcher},
        )

        assert calls == ["javbus", "javdb"]
        assert meta["provider"] == "javdb"
        assert meta["studio"] == "fallback studio"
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


def test_refresh_with_fallback_tries_comma_separated_number_aliases(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "fallback-number-aliases.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        config = ExternalMetadataConfig(default_provider="javdb", enabled_providers=("javbus", "javdb"))
        calls: list[tuple[str, str]] = []

        async def javbus_fetcher(number: str, provider: str = "javbus") -> ExternalMetadata:
            calls.append((provider, number))
            if number == "DASS-926":
                raise RuntimeError("javbus not found")
            return ExternalMetadata(number=number, provider=provider, title="DASS-00926 成功资料")

        async def javdb_fetcher(number: str, provider: str = "javdb") -> ExternalMetadata:
            calls.append((provider, number))
            return ExternalMetadata(number=number, provider=provider, title="不应请求 javdb")

        meta = await refresh_with_fallback(
            pool,
            ProviderChainContext(number="DASS-926,DASS-00926", title="DASS-926 DASS-00926"),
            config,
            requested_provider="javbus",
            now=NOW,
            provider_fetchers={"javbus": javbus_fetcher, "javdb": javdb_fetcher},
        )

        assert calls == [("javbus", "DASS-926"), ("javbus", "DASS-00926")]
        assert meta["status"] == "fresh"
        assert meta["provider"] == "javbus"
        assert meta["title"] == "DASS-00926 成功资料"
        read_back = await get_external_meta_for_chain(pool, "DASS-926,DASS-00926", ("javbus", "javdb"), now=NOW)
        assert read_back["status"] == "fresh"
        assert read_back["provider"] == "javbus"
        assert read_back["title"] == "DASS-00926 成功资料"
        await pool.close()

    asyncio.run(scenario())


def test_refresh_with_fallback_hides_provider_lookup_failures_when_all_sources_miss(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "fallback-all-provider-miss.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        config = ExternalMetadataConfig(default_provider="javdb", enabled_providers=("avwiki", "javbus", "javdb"))
        calls: list[str] = []

        async def avwiki_fetcher(_number: str, provider: str = "avwiki") -> ExternalMetadata:
            calls.append(provider)
            raise LookupError("not_found")

        async def javbus_fetcher(_number: str, provider: str = "javbus") -> ExternalMetadata:
            calls.append(provider)
            raise RuntimeError(
                "Client error '404 Not Found' for url 'https://www.javbus.com/420STH-122' "
                "For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/404"
            )

        async def javdb_fetcher(_number: str, provider: str = "javdb") -> ExternalMetadata:
            calls.append(provider)
            raise RuntimeError(
                "Client error '403 Forbidden' for url 'https://javdb.com/search?q=420STH-122&f=all' "
                "For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/403"
            )

        meta = await refresh_with_fallback(
            pool,
            ProviderChainContext(number="420STH-122", title="420STH-122 (MGS)"),
            config,
            now=NOW,
            provider_fetchers={
                "avwiki": avwiki_fetcher,
                "javbus": javbus_fetcher,
                "javdb": javdb_fetcher,
            },
        )

        assert calls == ["avwiki", "javbus", "javdb"]
        assert meta["status"] == "missing"
        assert meta["provider"] == "avwiki"
        assert meta["errorMessage"] == ""

        read_back = await get_external_meta_for_chain(pool, "420STH-122", ("avwiki", "javbus", "javdb"), now=NOW)
        assert read_back["status"] == "missing"
        assert read_back["provider"] == "avwiki"
        await pool.close()

    asyncio.run(scenario())


def test_default_enabled_providers_include_javbus_fallback() -> None:
    # javdb 站点常被 Cloudflare 挡（403），必须默认启用无盾的 javbus 作为兜底；
    # 否则 _filter_enabled 会把 javbus 过滤掉，链路塌成 ("javdb",) → 永远 403。
    assert "javbus" in DEFAULT_EXTERNAL_METADATA_ENABLED_PROVIDERS


def test_storage_config_default_enables_javbus_when_unconfigured() -> None:
    # storage 未配置 enabled_providers 时（默认状态），兜底不能只回落 javdb，
    # 必须保留 javbus，否则 refresh_with_fallback 永远只跑被盾的 javdb。
    config = external_metadata_config_from_storage({}, known_providers=registered_provider_names())
    assert "javbus" in config.enabled_providers


def test_legacy_storage_config_with_only_javdb_is_migrated_to_javbus_fallback() -> None:
    # 历史默认配置曾持久化 enabled_providers=["javdb"]；这不是用户显式禁用 javbus，
    # 否则升级后仍会把标准番号链路过滤成 ("javdb",)，继续撞 JavDB 403。
    config = external_metadata_config_from_storage(
        {
            "external_metadata": {
                "enabled": True,
                "default_provider": "javdb",
                "enabled_providers": ["javdb"],
                "ttl_seconds": 604800,
                "failure_cooldown_seconds": 43200,
                "rate_limit_window_seconds": 300,
                "rate_limit_max_requests": 10,
            }
        },
        known_providers=registered_provider_names(),
    )

    assert config.enabled_providers == DEFAULT_EXTERNAL_METADATA_ENABLED_PROVIDERS
    assert chain_for_context(ProviderChainContext(number="SIRO-5646", title="SIRO-5646"), config)[0] == "javbus"


def test_default_config_chain_keeps_javbus_for_normal_number() -> None:
    # 端到端锁定：默认配置 + 标准番号（如 LAX-005）链路必须含 javbus 且优先。
    config = external_metadata_config_from_storage({}, known_providers=registered_provider_names())
    chain = chain_for_context(ProviderChainContext(number="LAX-005", title="LAX-005"), config)
    assert chain[0] == "javbus"
    assert "javbus" in chain
