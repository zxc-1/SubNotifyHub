from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from domain.media_workflows.search import SearchQuery
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.config import Channel, SearchConfig, SearchSource, TelegramConfig
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.secrets import SecretsStore


@pytest.mark.asyncio
async def test_public_search_uses_whole_page_cursor_and_keeps_partial_hits(tmp_path):
    from integrations.media_workflows.tg_public_search import TelegramPublicSource
    from services.media_workflows.search.coordinator import SearchCoordinator
    from services.media_workflows.search.normalizer import ResourceNormalizer

    path = tmp_path / "search.db"
    await apply_migrations(path)
    db = await Db.open(path)
    secrets = SecretsStore(db, MediaSecretVault.initialize(path))
    seen = []

    async def fetch(url, timeout):
        parsed = urlsplit(url)
        args = parse_qs(parsed.query)
        assert args["q"] == ["作品"]
        seen.append((parsed.path, args.get("before")))
        if parsed.path.endswith("bad"):
            return httpx.Response(503)
        if "before" not in args:
            return httpx.Response(
                200,
                text='<div class="tgme_widget_message" data-post="sample/12"><div class="tgme_widget_message_text">'
                '作品 2023<br><a href="https://115.com/s/abc?pwd=abcd">链接</a></div></div>'
                '<div class="tgme_widget_message" data-post="sample/7"></div>',
            )
        return httpx.Response(200, text='<div class="tgme_widget_message" data-post="sample/7"></div>')

    try:
        config = SearchConfig(
            sources=[SearchSource(id="tg_public", enabled=True)],
            tg=TelegramConfig(
                channels=[
                    Channel(channel_id="sample", cloud_tags=["quark"]),
                    Channel(channel_id="bad"),
                    Channel(channel_id="-10001", access="private"),
                ]
            ),
        )
        normalizer = ResourceNormalizer(secrets, owner_ref="library:default")
        source = TelegramPublicSource(config, normalizer, fetch)
        coordinator = SearchCoordinator(config, {"tg_public": source})
        result = await coordinator.search(SearchQuery("movie", 3, "作品", None, 2023, (), (), (), (), (), ("share", "magnet"), False))
        assert ("/s/sample", ["7"]) in seen
        assert {path for path, _ in seen} == {"/s/sample", "/s/bad"}
        assert result.status == "partial" and result.truncated
        assert len(result.hits) == 1
        assert result.outcomes[0].channel_errors == {"sample": "TELEGRAM_CURSOR_REPEATED", "bad": "TELEGRAM_PUBLIC_HTTP_ERROR"}
        record = await secrets.get(result.hits[0].secret_ref, purpose="share_access", owner_ref="library:default", now_ms=0)
        assert record["share_code"] == "abc" and record["receive_code"] == "abcd"
        assert "pwd=abcd" not in repr(result)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_public_channels_report_latest_retry_time_alongside_independent_results():
    from integrations.media_workflows.tg_public_search import TelegramPublicSource
    from services.media_workflows.search.coordinator import SearchCoordinator
    from services.media_workflows.search.results import source_outcome_view
    from services.media_workflows.stores.events import timestamp

    responses = {
        "failed": httpx.Response(502),
        "later": httpx.Response(429, headers={"Retry-After": "Thu, 01 Jan 1970 00:00:20 GMT"}),
        "earlier": httpx.Response(429, headers={"Retry-After": "12"}),
        "complete": httpx.Response(200, text='<div class="tgme_channel_history"></div>'),
    }
    calls = []

    async def fetch(url, timeout):
        channel = urlsplit(url).path.rsplit("/", 1)[1]
        calls.append(channel)
        return responses[channel]

    config = SearchConfig(sources=[SearchSource(id="tg_public", enabled=True)], tg=TelegramConfig(channels=[Channel(channel_id=name) for name in responses]))
    source = TelegramPublicSource(config, None, fetch, clock=lambda: 1000)
    query = SearchQuery("movie", 42, "Fixture", None, None, (), (), (), (), (), ("share", "magnet"), False)
    result = await SearchCoordinator(config, {"tg_public": source}, clock=lambda: 1000).search(query)
    (outcome,) = result.outcomes
    assert sorted(calls) == sorted(responses) and result.status == "partial"
    assert outcome.channel_errors == {"failed": "TELEGRAM_PUBLIC_HTTP_ERROR", "later": "PROVIDER_RATE_LIMITED", "earlier": "PROVIDER_RATE_LIMITED"}
    assert (outcome.error_code, outcome.requests, outcome.pages, outcome.retry_at_ms) == ("PROVIDER_RATE_LIMITED", 4, 1, 20_000)
    assert source_outcome_view(outcome)["retry_at"] == timestamp(20_000)
