import gzip

import httpx
import pytest

from domain.media_workflows.errors import MediaWorkflowError


def test_merge_schema_preserves_each_title_link_password_pair():
    from integrations.media_workflows.pansou import parse_pansou_response

    rows = parse_pansou_response(
        {
            "code": 0,
            "data": {
                "total": 2,
                "merged_by_type": {
                    "quark": [{"url": "https://pan.quark.cn/s/example_a", "note": "Example A", "password": "xx"}],
                    "115": [{"url": "https://115.com/s/example_b", "note": "Example B"}],
                },
            },
        }
    )
    assert [(row["title"], row["url"], row["password"]) for row in rows] == [
        ("Example A", "https://pan.quark.cn/s/example_a", "xx"),
        ("Example B", "https://115.com/s/example_b", None),
    ]


def test_pansou_accepts_unambiguous_empty_response_only():
    from integrations.media_workflows.pansou import parse_pansou_response

    assert parse_pansou_response({"code": 0, "data": {"total": 0}}) == []
    for payload in ({"unexpected": []}, {"code": 0, "data": {"total": 2}}, {"code": 0, "data": {"total": 1, "merged_by_type": []}}):
        with pytest.raises(MediaWorkflowError) as exc:
            parse_pansou_response(payload)
        assert exc.value.code == "SEARCH_SCHEMA_UNSUPPORTED"


@pytest.mark.asyncio
@pytest.mark.parametrize(("over_limit", "chunked"), [(False, False), (False, True), (True, False)])
async def test_pansou_streams_gzip_with_a_decoded_body_limit(monkeypatch, over_limit, chunked):
    from integrations.media_workflows.pansou import PansouSource

    limit = 1_048_576
    body = b'{"code":0,"data":{"total":0}}'.ljust(limit + int(over_limit))
    encoded = gzip.compress(body)
    headers = {"Content-Encoding": "gzip", "Content-Type": "application/json", "Retry-After": "12"}
    if chunked:
        headers["Transfer-Encoding"] = "chunked"
    else:
        headers["Content-Length"] = str(len(encoded))

    def respond(request):
        return httpx.Response(200, headers=headers, stream=httpx.ByteStream(encoded))

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))

    if over_limit:
        with pytest.raises(MediaWorkflowError) as exc:
            await PansouSource._get("https://pansou.invalid/api/search", {}, 5)
        assert exc.value.code == "SEARCH_RESPONSE_TOO_LARGE"
        return

    response = await PansouSource._get("https://pansou.invalid/api/search", {}, 5)
    assert response.status_code == 200
    assert response.json() == {"code": 0, "data": {"total": 0}}
    assert len(response.content) == limit
    assert response.headers["Content-Length"] == str(limit)
    assert response.headers["Content-Type"] == "application/json"
    assert response.headers["Retry-After"] == "12"
    assert "Content-Encoding" not in response.headers and "Transfer-Encoding" not in response.headers


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", (1, 2))
async def test_disallowed_provider_does_not_displace_an_allowed_magnet(tmp_path, limit):
    from domain.media_workflows.search import SearchQuery
    from integrations.media_workflows.pansou import PansouSource
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.config import PansouConfig, SearchConfig, SearchSource
    from services.media_workflows.db import Db
    from services.media_workflows.migrations import apply_migrations
    from services.media_workflows.search.coordinator import SearchCoordinator
    from services.media_workflows.search.normalizer import ResourceNormalizer
    from services.media_workflows.stores.secrets import SecretsStore

    async def get(url, params, timeout):
        assert url == "https://pansou.invalid/api/search" and params["cloud_types"] == "115,magnet"
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "total": 3,
                    "merged_by_type": {
                        "quark": [
                            {"url": "https://pan.quark.cn/s/first", "note": "Fixture 2024"},
                            {"url": "https://pan.quark.cn/s/second", "note": "Fixture 2024"},
                        ],
                        "magnet": [{"url": f"magnet:?xt=urn:btih:{'a' * 40}", "note": "Fixture 2024"}],
                    },
                },
            },
        )

    path = tmp_path / "pansou.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        secrets = SecretsStore(db, MediaSecretVault.initialize(path))
        config = SearchConfig(sources=[SearchSource(id="pansou", enabled=True)], max_hits=limit, pansou=PansouConfig(base_url="https://pansou.invalid"))
        source = PansouSource(config, ResourceNormalizer(secrets, owner_ref="library:default"), get=get)
        query = SearchQuery("movie", 1, "Fixture", None, 2024, (), (), (), (), (), ("share", "magnet"), False)
        result = await SearchCoordinator(config, {"pansou": source}).search(query)
        assert result.status == "success" and not result.truncated
        (hit,) = result.hits
        assert hit.resource_kind == "magnet" and hit.secret_ref
        (outcome,) = result.outcomes
        assert len(outcome.hits) == limit
        assert [row.provider_id for row in outcome.hits if row.resource_kind == "share"] == ["quark"] * (limit - 1)
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(("header", "expected"), [("12", 13_000), ("Thu, 01 Jan 1970 00:00:20 GMT", 20_000), ("n/a", None)])
async def test_rate_limit_preserves_completed_keyword_and_server_retry_time(header, expected):
    from domain.media_workflows.search import SearchQuery
    from integrations.media_workflows.pansou import PansouSource
    from services.media_workflows.config import SearchConfig
    from services.media_workflows.search.coordinator import SearchCoordinator
    from services.media_workflows.search.results import source_outcome_view
    from services.media_workflows.stores.events import timestamp

    calls = []

    async def fetch(url, params, timeout):
        calls.append(params["kw"])
        if params["kw"] == "First":
            return httpx.Response(200, json={"code": 0, "data": {"total": 0}})
        return httpx.Response(429, headers={"Retry-After": header})

    config = SearchConfig.model_validate({"sources": [{"id": "pansou", "enabled": True}], "pansou": {"base_url": "https://fixture.invalid"}})
    source = PansouSource(config, None, get=fetch, clock=lambda: 1000)
    query = SearchQuery("movie", 42, "Second", "Unused", None, (), (), ("First",), (), (), ("share", "magnet"), False)
    result = await SearchCoordinator(config, {"pansou": source}, clock=lambda: 1000).search(query)
    (outcome,) = result.outcomes
    assert calls == ["First", "Second"] and result.status == "partial"
    assert (outcome.status, outcome.error_code, outcome.requests, outcome.pages, outcome.retry_at_ms) == ("partial", "PROVIDER_RATE_LIMITED", 2, 1, expected)
    assert source_outcome_view(outcome)["retry_at"] == timestamp(expected)
