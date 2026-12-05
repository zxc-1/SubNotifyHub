import asyncio

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import MediaEvidence
from domain.media_workflows.search import ResourceHit, SearchQuery
from integrations.media_workflows.telegram_adapter import TelegramMessage
from services.media_workflows.config import Channel, SearchConfig, TelegramConfig, TelegramProxy

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(("max_pages", "count", "offsets"), [(1, 50, [0]), (2, 100, [0, 56]), (3, 105, [0, 56, 6])])
async def test_private_channel_search_reads_fifty_messages_per_configured_page(max_pages, count, offsets):
    from services.media_workflows.search.telegram_private import TelegramPrivateSource

    messages = tuple(TelegramMessage(i, "Film", (), None) for i in range(105, 0, -1))
    calls, observed = [], []

    class Sessions:
        async def search_messages(self, generation, channel_id, keyword, limit, before):
            calls.append((limit, before))
            return tuple(item for item in messages if not before or item.message_id < before)[:limit]

    async def normalize(message, provenance, query):
        observed.append((message.message_id, provenance.page))
        return ()

    config = SearchConfig(max_pages=max_pages, tg=TelegramConfig(channels=[Channel(channel_id="-442", access="private")]))
    source = TelegramPrivateSource(Sessions(), config, generation=1, normalizer=normalize, clock=lambda: 0)
    query = SearchQuery("movie", 1, "Film", None, None, (), (), (), (), (), ("share",), False)
    outcome = await source.discover(query, ("Film",), 1000)
    assert calls == [(50, offset) for offset in offsets]
    assert observed == [(105 - index, index // 50 + 1) for index in range(count)]
    assert (outcome.pages, outcome.truncated) == (len(offsets), count < 105)


@pytest.mark.parametrize(
    ("providers", "kinds", "expected"),
    [
        (("pan115",), ("share",), ["b", "a"]),
        (("cloud189",), ("share",), ["c"]),
        (("quark",), ("share",), ["b", "c", "a"]),
        (("pan115",), ("magnet",), ["b", "c", "a"]),
        (("pan115",), ("share", "magnet"), ["b", "c", "a"]),
    ],
)
async def test_private_share_search_uses_matching_cloud_tags_when_available(providers, kinds, expected):
    from services.media_workflows.search.telegram_private import TelegramPrivateSource

    visited = []

    class Sessions:
        async def search_messages(self, generation, channel_id, keyword, limit, before):
            visited.append(channel_id)
            return ()

    async def normalize(*args):
        pytest.fail("An empty channel has no messages to normalize")

    config = SearchConfig(
        tg=TelegramConfig(
            channels=[
                Channel(channel_id="a", access="private", priority=1, cloud_tags=["pan115"]),
                Channel(channel_id="b", access="private", priority=3, cloud_tags=["drive115"]),
                Channel(channel_id="c", access="private", priority=2, cloud_tags=["tianyiyun"]),
                Channel(channel_id="off", access="private", enabled=False, cloud_tags=["quark"]),
                Channel(channel_id="public", access="public", cloud_tags=["quark"]),
            ]
        )
    )
    source = TelegramPrivateSource(Sessions(), config, generation=1, normalizer=normalize, clock=lambda: 0)
    query = SearchQuery("movie", 1, "Film", None, None, (), (), (), (), providers, kinds, True)
    result = await source.discover(query, ("Film",), 1000)
    assert visited == expected
    assert (result.status, result.requests) == ("success", len(expected))


async def test_private_source_normalizes_pages_and_keeps_partial_results_on_channel_error():
    from services.media_workflows.search.telegram_private import TelegramPrivateSource

    requests = []

    class Sessions:
        async def generation(self):
            return 7

        async def search_messages(self, generation, channel_id, keyword, limit, before):
            requests.append((generation, channel_id, keyword, limit, before))
            if channel_id == "-10020":
                raise MediaWorkflowError("TELEGRAM_CHANNEL_ACCESS_DENIED", "secret upstream URL")
            return (TelegramMessage(10, "title", ("encrypted.example",), 5000),)

    async def normalize(message, provenance, query):
        assert message.text == "title"
        assert message.links == ("encrypted.example",)
        return (
            ResourceHit(
                str(message.message_id),
                "share",
                "ready",
                "pan115",
                {"label": message.text},
                None,
                MediaEvidence(message.text, None, (), {}, 0, ()),
                None,
                None,
                (provenance,),
            ),
        )

    config = SearchConfig(
        tg=TelegramConfig(
            channels=[
                Channel(channel_id="-10020", priority=4, access="private"),
                Channel(channel_id="-10010", priority=5, access="private"),
                Channel(channel_id="public", priority=99),
            ]
        )
    )
    source = TelegramPrivateSource(Sessions(), config, generation=7, normalizer=normalize, clock=lambda: 0)
    query = SearchQuery("movie", 1, "title", None, None, (), (), (), (), (), ("share",), False)
    outcome = await source.discover(query, ("title",), 1000)
    assert [call[1] for call in requests] == ["-10010", "-10020"]
    assert {call[0] for call in requests} == {7}
    assert outcome.status == "partial"
    assert outcome.requests == 2
    assert outcome.hits[0].provenance[0].channel_id == "-10010"
    assert outcome.channel_errors == {"-10020": "TELEGRAM_CHANNEL_ACCESS_DENIED"}
    assert "secret upstream URL" not in repr(outcome)


async def test_private_source_ends_immediately_on_generation_change():
    from services.media_workflows.search.telegram_private import TelegramPrivateSource

    class Sessions:
        calls = 0

        async def search_messages(self, generation, channel_id, keyword, limit, before):
            self.calls += 1
            if self.calls == 1:
                return (TelegramMessage(3, "title", (), 0),)
            raise MediaWorkflowError("SESSION_IDENTITY_CHANGED", "changed")

    async def normalize(message, provenance, query):
        return (
            ResourceHit(
                "3",
                "share",
                "ready",
                "pan115",
                {"label": "title"},
                None,
                MediaEvidence("title", None, (), {}, 0, ()),
                None,
                None,
                (provenance,),
            ),
        )

    sessions = Sessions()
    channel_config = TelegramConfig(channels=[Channel(channel_id="-10010", access="private")])
    source = TelegramPrivateSource(
        sessions,
        SearchConfig(tg=channel_config),
        generation=8,
        normalizer=normalize,
        clock=lambda: 0,
    )
    query = SearchQuery("movie", 1, "title", None, None, (), (), (), (), (), ("share",), False)
    outcome = await source.discover(query, ("first", "second", "third"), 1000)

    assert outcome.status == "failed"
    assert outcome.error_code == "SESSION_IDENTITY_CHANGED"
    assert outcome.hits == ()
    assert sessions.calls == 2


@pytest.mark.parametrize("scheme", ["http", "socks5"])
async def test_public_transport_uses_proxy_and_never_falls_back(scheme):
    from integrations.media_workflows.telegram_http import telegram_http_get

    traffic = asyncio.get_running_loop().create_future()
    closed = asyncio.Event()

    async def proxy(reader, writer):
        try:
            if scheme == "socks5":
                assert await reader.readexactly(3) == b"\x05\x01\x00"
                writer.write(b"\x05\x00")
                await writer.drain()
                request = await reader.readexactly(5)
                assert request[:4] == b"\x05\x01\x00\x03"
                assert await reader.readexactly(request[4]) == b"example.invalid"
                assert await reader.readexactly(2) == b"\x00\x50"
                writer.write(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
                await writer.drain()
            request = await reader.readuntil(b"\r\n\r\n")
            traffic.set_result(request.splitlines()[0])
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\nhello")
            await writer.drain()
        except Exception as exc:
            if not traffic.done():
                traffic.set_exception(exc)
        finally:
            writer.close()
            await writer.wait_closed()
            closed.set()

    server = await asyncio.start_server(proxy, "127.0.0.1", 0)
    async with server:
        proxy_config = TelegramProxy(enabled=True, scheme=scheme, host="127.0.0.1", port=server.sockets[0].getsockname()[1])
        response = await telegram_http_get("http://example.invalid/telegram?q=%E5%B9%B4", proxy=proxy_config, timeout=2)
        assert response.content == b"hello"
        assert (await asyncio.wait_for(traffic, 1)).endswith(b"/telegram?q=%E5%B9%B4 HTTP/1.1")
        await asyncio.wait_for(closed.wait(), 1)

    with pytest.raises(MediaWorkflowError) as exc:
        await telegram_http_get("http://127.0.0.1:1/unreachable", proxy=proxy_config, timeout=1)
    assert exc.value.code == "TELEGRAM_PROXY_UNAVAILABLE"


async def test_public_proxy_is_configurable_without_telegram_app_credentials():
    from services.media_workflows.config import TelegramPrivate
    from services.media_workflows.search.telegram_sessions import load_telegram_proxy

    config = TelegramPrivate(proxy=TelegramProxy(enabled=True, host="127.0.0.1", port=1080))

    class Secrets:
        async def get(self, *args, **kwargs):
            pytest.fail("a public search without proxy auth must not load user credentials")

    assert await load_telegram_proxy(config, Secrets(), 1) == (config.proxy, None)


async def test_private_source_reports_budget_timeout_during_normalization():
    from services.media_workflows.search.telegram_private import TelegramPrivateSource

    class Sessions:
        async def search_messages(self, *args):
            return (TelegramMessage(3, "title", (), 0),)

        async def generation(self):
            return 1

    async def normalize(*args):
        await asyncio.sleep(20)

    config = SearchConfig(tg=TelegramConfig(channels=[Channel(channel_id="-10010", access="private")]))
    source = TelegramPrivateSource(Sessions(), config, generation=1, normalizer=normalize, clock=lambda: 0)
    query = SearchQuery("movie", 1, "title", None, None, (), (), (), (), (), ("share",), False)
    result = await source.discover(query, ("title",), 5)
    assert result.truncated
    assert result.error_code == "SEARCH_BUDGET_EXCEEDED"
