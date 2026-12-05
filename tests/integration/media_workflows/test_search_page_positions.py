"""Exercise each documented continuation against changing read-only transports."""

import json
from dataclasses import asdict, replace
from urllib.parse import unquote

import httpx
import pytest

from domain.media_workflows.jobs import CommandContext, JobCommand
from domain.media_workflows.policies import QualityPolicy
from domain.media_workflows.search import SearchQuery
from integrations.media_workflows import crawler_search
from integrations.media_workflows.pansou import PansouSource
from integrations.media_workflows.telegram_adapter import TelegramBotResult, TelegramMessage
from services.media_workflows.config import MediaConfig
from services.media_workflows.jobs.registry import JobExecution
from services.media_workflows.search.selector import CandidatePolicy


class WorkerStopped(BaseException):
    pass


_WORDS = ("Fixture", "Alternate")
_TITLE = "Fixture 2025"
_MAGNET = "magnet:?xt=urn:btih:" + "c" * 40 + "&tr=https://fixture.invalid/tracker-marker"


class _PagedTransports:
    """Read-only fakes for every source: the first worker stops while reading the second page or term."""

    def __init__(self, *, quality_upgrade, rotated):
        self.quality_upgrade, self.rotated = quality_upgrade, rotated
        self.stage = 1
        self.calls = []

    def fetch(self, second):
        self.calls.append(2 if second else 1)
        if second and self.stage == 1:
            raise WorkerStopped
        return not second and self.stage == 1

    async def pansou(self, url, params, timeout):
        first_term = self.fetch(params["kw"] == _WORDS[1])
        if self.quality_upgrade:
            # The first worker stores a pre-upgrade checkpoint without a discovery rejection.
            note, digit = ("Fixture 2025.1080p", "a") if first_term else ("Fixture 2025.2160p", "b")
            rows = [{"note": note, "url": "magnet:?xt=urn:btih:" + digit * 40}]
        else:
            rows = [{"note": _TITLE, "url": _MAGNET}] if first_term else []
        return httpx.Response(200, json={"code": 0, "data": {"total": len(rows), "merged_by_type": {"magnet": rows}}})

    async def web(self, url, timeout):
        hit = self.fetch(_WORDS[1] in unquote(url))
        body = f'<article><h2>{_TITLE}</h2><a href="{_MAGNET}">磁力</a></article>' if hit else "<main></main>"
        return httpx.Response(200, headers={"Content-Type": "text/html"}, text=body)

    async def bot(self, generation, handle, term, limit):
        return (TelegramBotResult("fixture", _TITLE, (_MAGNET,)),) if self.fetch(term == _WORDS[1]) else ()

    async def generation(self):
        return 8 if self.stage == 2 and self.rotated else 7

    async def private(self, generation, channel, term, limit, before):
        if not self.fetch(before != 0):
            return ()
        return tuple(TelegramMessage(200 - index, _TITLE if index == 0 else "", (_MAGNET,) if index == 0 else (), None) for index in range(limit))

    async def pool(self):
        return object()

    async def crawler(self, pool, *, query, has_tasks):
        if self.fetch(bool(query["cursor"])):
            return {"rows": [{"item_id": 1, "title": _TITLE, "magnet": _MAGNET}], "next_cursor": "2025-01-01|1"}
        return {"rows": [], "next_cursor": ""}


class _Dian115Sdk:
    def __init__(self, transports):
        self.transports = transports

    async def account_identity(self, app):
        return "other-id" if self.transports.stage == 2 and self.transports.rotated else "fixture-id"

    async def request(self, app, path, params):
        assert path.endswith("/list-shares")
        hit = self.transports.fetch(params["page"] == 2)
        item = {"share_id": "known", "title": _TITLE, "share_kind": "offline", "offline_type": "magnet", "is_unlocked": True, "share_url": _MAGNET}
        other = {"share_id": "excluded", "title": "Other", "share_kind": "offline", "offline_type": "unknown", "is_unlocked": False}
        return {"items": [item if hit else other], "total": 2}


async def _search_config(rt, source, access, transports):
    config = {"sources": [{"id": source, "enabled": True}], "max_keywords": 2 if access in {"web", "telegram_bot"} or source == "pansou" else 1, "max_pages": 2}
    if transports.quality_upgrade:
        config["max_hits"] = 1
    if access:
        config[source] = {"access_mode": access}
    if access == "api":
        ref = await rt.secrets.put(
            {"api_key": "fixture-credential-marker"}, purpose="search_credential", owner_ref="search:dian115", created_at_ms=rt.jobs.clock()
        )
        config[source].update({"credential_ref": ref, "sdk_binding_ref": "fixture"})
        rt.search_sites.dian115_bindings = {"fixture": _Dian115Sdk(transports)}
    if access == "telegram_bot":
        config[source]["bot_username"] = "FixtureBot"
    config.update({"tg": {"channels": [{"channel_id": "-10020", "access": "private"}]}, "pansou": {"base_url": "https://fixture.invalid"}})
    return config


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "rotated"),
    [
        *((mode, False) for mode in ("pansou", "re0.web", "dian115.web", "re0.telegram_bot", "dian115.telegram_bot", "tg_private", "crawler", "dian115.api")),
        ("pansou.quality_upgrade", False),
        *((mode, True) for mode in ("re0.telegram_bot", "tg_private", "dian115.api")),
    ],
)
async def test_completed_page_or_term_is_never_read_again(media_client, monkeypatch, mode, rotated):
    rt = media_client.runtime
    source, _, access = mode.partition(".")
    quality_upgrade = access == "quality_upgrade"
    if quality_upgrade:
        access = ""
    words = _WORDS
    transports = _PagedTransports(quality_upgrade=quality_upgrade, rotated=rotated)
    calls = transports.calls
    config = await _search_config(rt, source, access, transports)
    rt.search_sites.web_fetch = transports.web
    monkeypatch.setattr(PansouSource, "_get", staticmethod(transports.pansou))
    monkeypatch.setattr(rt.telegram, "search_bot", transports.bot)
    monkeypatch.setattr(rt.telegram, "search_messages", transports.private)
    monkeypatch.setattr(rt.telegram, "generation", transports.generation)
    monkeypatch.setattr(crawler_search, "query_items_page", transports.crawler)
    rt.search.crawler_pool = transports.pool
    actor = CommandContext("admin:fixture", "admin_api", "fixture", "trace", "fixture")
    await rt.jobs.create(JobCommand("subscription.search", "fixture", "once", {"telegram_generation": 7}, 1, "library:default", actor))
    claim = await rt.jobs.claim("fixture", rt.jobs.clock(), 60_000)
    execution = JobExecution(claim, await rt.jobs.execution_details(claim), rt.jobs, actor, "span")
    query = SearchQuery("movie", 42, *words, 2025, (), (), (), (), (), ("magnet",), False)
    media_config = MediaConfig.model_validate({"search": config})

    async def search(run):
        policy = CandidatePolicy({"mode": "all"}, QualityPolicy(1, min_resolution="2160p")) if quality_upgrade and transports.stage == 2 else None
        return await rt.search.discover_for_job(run, query, media_config, source_override=(source,), manual_sources=[], candidate_policy=policy)

    with pytest.raises(WorkerStopped):
        await search(execution)
    running = await rt.jobs.execution_details(claim)
    checkpoint = next(step["checkpoint"] for step in running["steps"] if step["key"] == "source.1")
    owner = f"search:{claim.job_id}:source.1"
    private_page = await rt.secrets.get(checkpoint["page_ref"], purpose="share_access", owner_ref=owner, now_ms=rt.jobs.clock())
    assert "magnet:?" not in str(private_page) and "tracker-marker" not in str(private_page) and "credential-marker" not in str(private_page)
    assert len(private_page["0"]["outcome"]["hits"]) == 1 and checkpoint["requests_dispatched"] == 2
    transports.stage = 2
    _, _, result = await search(replace(execution, job=running))
    if rotated:
        assert calls == [1, 2] and result.status == "failed" and not result.hits
        assert result.outcomes[0].error_code == ("SOURCE_ACCOUNT_IDENTITY_CHANGED" if access == "api" else "SESSION_IDENTITY_CHANGED")
        return
    assert calls == [1, 2, 2]
    assert len(result.hits) == 1 and (result.hits[0].evidence.title, result.hits[0].evidence.year) == ("Fixture", 2025)
    assert result.hits[0].secret_ref and result.hits[0].provenance[0].page == (2 if quality_upgrade else 1)
    assert result.outcomes[0].requests == 3
    if quality_upgrade:
        assert result.hits[0].evidence.quality["resolution"] == "2160p" and result.hits[0].provenance[0].query == words[1]
        assert result.outcomes[0].pages == 2 and result.outcomes[0].truncated
    steps = await rt.db.fetchall("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=?", (claim.job_id,))
    assert all("tracker-marker" not in row[0] and "credential-marker" not in row[0] and "magnet:?" not in row[0] for row in steps)
    assert (await rt.db.fetchone("SELECT count(*) FROM mw_secrets WHERE owner_ref=?", (owner,)))[0] == 1
    if mode == "pansou":
        await rt.jobs.finish(claim, "succeeded", {})
        await rt.jobs.create(JobCommand("subscription.search", "fixture", "next-round", {"telegram_generation": 7}, 1, "library:default", actor))
        next_claim = await rt.jobs.claim("fixture", rt.jobs.clock(), 60_000)
        _, _, fresh = await search(replace(execution, claim=next_claim, job=await rt.jobs.execution_details(next_claim)))
        assert calls == [1, 2, 2, 1, 2] and fresh.hits == ()


@pytest.mark.asyncio
@pytest.mark.parametrize(("duplicate", "byte_limit", "rejected"), [(False, False, False), (True, False, False), (False, True, False), (False, False, True)])
async def test_concurrent_channel_progress_prioritizes_configured_order_and_merges_duplicates(media_client, duplicate, byte_limit, rejected):
    from domain.media_workflows.errors import MediaWorkflowError
    from domain.media_workflows.search import ResourceProvenance, SourceOutcome
    from ports.media_workflows.search import SearchPosition, SearchStream
    from services.media_workflows.search.checkpoints import SearchCheckpoints
    from services.media_workflows.search.normalizer import ResourceNormalizer

    rt = media_client.runtime
    actor = CommandContext("admin:fixture", "admin_api", "fixture", "trace", "fixture")
    await rt.jobs.create(JobCommand("subscription.search", "fixture", "once", {}, 1, "library:default", actor))
    claim = await rt.jobs.claim("fixture", rt.jobs.clock(), 60_000)
    execution = JobExecution(claim, await rt.jobs.execution_details(claim), rt.jobs, actor, "span")
    query = SearchQuery("movie", 42, "Fixture", None, 2025, (), (), (), (), (), ("magnet",), False)
    candidate_policy = CandidatePolicy({"mode": "all"}, QualityPolicy(1, min_resolution="2160p")) if rejected else None
    normalizer = ResourceNormalizer(rt.secrets, owner_ref="library:default", candidate_policy=candidate_policy)
    position = SearchPosition(page=2, cursor=20)
    outcomes = []
    for stream in range(2):
        letter = "a" if stream == 0 or duplicate else "b"
        source = ResourceProvenance("tg_public", "Fixture", f"channel{stream}", str(20 + stream), 1, None)
        resolution = "1080p" if stream else "2160p"
        hit = await normalizer.normalize("magnet:?xt=urn:btih:" + letter * 40, f"Fixture.2025.{resolution}", None, query, source)
        outcomes.append(SourceOutcome("tg_public", "success", (hit,), 1, 1, False, None, None, {}))
    one_hit = {0: asdict(SearchStream(position, outcomes[0])), 1: asdict(SearchStream(position, replace(outcomes[1], hits=())))}
    cap = len(json.dumps(one_hit, ensure_ascii=False, separators=(",", ":")).encode())
    config = MediaConfig.model_validate({"search": {"max_result_bytes": cap} if byte_limit else {"max_hits": 1}})
    evidence = SearchCheckpoints(execution, rt.db, rt.secrets, config)
    await evidence.begin(1, "tg_public", rt.jobs.clock() + 10_000)
    pages = await evidence.pages(1, "tg_public", query)
    await pages.save(position, outcomes[1], stream=1)  # Lower-priority transport finishes first.
    if duplicate or rejected:
        await pages.save(position, outcomes[0])
    else:
        with pytest.raises(MediaWorkflowError, match="Search page evidence reached its limit"):
            await pages.save(position, outcomes[0])
    restored = SearchCheckpoints(replace(execution, job=await rt.jobs.execution_details(claim)), rt.db, rt.secrets, config)
    page = await restored.pages(1, "tg_public", query)
    (hit,) = page.partial("SEARCH_BUDGET_EXCEEDED").hits
    assert [origin.channel_id for origin in hit.provenance] == (["channel0", "channel1"] if duplicate else ["channel0"])
    if rejected:
        assert page.stream(1).outcome.truncated and not page.full
        await page.attempt()
    if byte_limit:
        content = await rt.secrets.get(
            restored.steps["source.1"]["page_ref"], purpose="share_access", owner_ref=f"search:{claim.job_id}:source.1", now_ms=rt.jobs.clock()
        )
        assert len(json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode()) == cap


@pytest.mark.asyncio
async def test_finishing_a_page_after_its_proxy_credential_is_revoked_removes_prior_hits(media_client, monkeypatch):
    from integrations.media_workflows import search_sources

    rt = media_client.runtime
    actor = CommandContext("admin:fixture", "admin_api", "fixture", "trace", "fixture")
    await rt.jobs.create(JobCommand("subscription.search", "fixture", "once", {}, 1, "library:default", actor))
    claim = await rt.jobs.claim("fixture", rt.jobs.clock(), 60_000)
    execution = JobExecution(claim, await rt.jobs.execution_details(claim), rt.jobs, actor, "span")
    scope = {"purpose": "search_credential", "owner_ref": "search:tg_private"}
    ref = await rt.secrets.put({"proxy_auth": {"username": "fixture", "password": "fixture-marker"}}, **scope, created_at_ms=rt.jobs.clock())
    config = MediaConfig.model_validate(
        {
            "search": {
                "sources": [{"id": "tg_public", "enabled": True}],
                "tg": {"channels": [{"channel_id": "fixture"}]},
                "tg_private": {"credential_ref": ref, "proxy": {"enabled": True, "host": "fixture.invalid", "port": 8080}},
            }
        }
    )

    async def transport(url, **kwargs):
        if "before=" in url:
            assert await rt.secrets.revoke(ref, **scope, now_ms=rt.jobs.clock())
            page = '<div class="tgme_channel_history"></div>'
        else:
            link = "magnet:?xt=urn:btih:" + "d" * 40
            page = (
                f'<div class="tgme_widget_message" data-post="fixture/4"><div class="tgme_widget_message_text">Fixture<br><a href="{link}">磁力</a></div></div>'
            )
        return httpx.Response(200, text=page)

    monkeypatch.setattr(search_sources, "telegram_http_get", transport)
    query = SearchQuery("movie", 42, "Fixture", None, None, (), (), (), (), (), ("magnet",), False)
    _, _, result = await rt.search.discover_for_job(execution, query, config, source_override=("tg_public",), manual_sources=[])
    assert result.status == "failed" and not result.hits and result.outcomes[0].error_code == "CREDENTIAL_UNAVAILABLE"


@pytest.mark.asyncio
async def test_api_sources_advertise_only_verified_page_parameters(media_client):
    from types import SimpleNamespace

    from integrations.hdhive.openapi import HDHiveApplication, HDHiveOpenAPI
    from integrations.media_workflows.re0_search import Re0Source
    from services.media_workflows.config import SearchConfig

    rt = media_client.runtime
    async with rt.db.transaction() as tx:
        await rt.config.update_in(tx, 1, {"search": {"dian115": {"access_mode": "api"}, "re0": {"access_mode": "api"}}}, "test")
    sources = (await media_client.get("/api/media/search/sources")).json()["data"]["items"]
    assert {s["id"]: s["supports_pagination"] for s in sources if s["id"] in {"dian115", "re0"}} == {"dian115": True, "re0": False}
    calls = []

    async def get(method, url, **kwargs):
        calls.append((method, url))
        return httpx.Response(200, json={"success": True, "data": [], "meta": {"total": 2}})

    class Account:
        api = HDHiveOpenAPI(verified_base_urls=("https://hdhive.com",), request=get)

        async def generation(self):
            return 1

        async def credentials(self, **kwargs):
            return SimpleNamespace(
                app=HDHiveApplication("https://hdhive.com", "fixture", "fixture-app", "https://fixture.invalid/return"), access_token="fixture"
            )

    query = SearchQuery("movie", 42, "Fixture", None, None, (), (), (), (), (), ("magnet",), False)
    result = await Re0Source(SearchConfig(), Account(), None, generation=1).discover(query, (), rt.jobs.clock() + 5000)
    assert result.status == "partial" and result.error_code == "SEARCH_PAGINATION_UNVERIFIED" and result.truncated
    assert calls == [("GET", "https://hdhive.com/api/open/resources/movie/42")]
