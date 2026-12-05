import json
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from integrations.hdhive.openapi import HDHiveOpenAPI
from integrations.media_workflows.pansou import PansouSource
from integrations.media_workflows.secret_vault import MediaSecretVault
from integrations.media_workflows.telegram_adapter import TelegramMessage
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.events import wall_time_ms
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app


@pytest.mark.asyncio
@pytest.mark.parametrize("inline_titles", (True, False))
async def test_private_text_url_entities_keep_their_original_title(media_client, inline_titles):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from telethon.tl import types

    from domain.media_workflows.search import ResourceProvenance, SearchQuery
    from integrations.media_workflows.telegram_adapter import TelethonUser
    from services.media_workflows.search.normalizer import ResourceNormalizer

    titles = ("Other Film 2022", "Film 2024")
    text = "🎬\n" + (" | ".join(titles) if inline_titles else "\n".join(f"{title}\n下载" for title in titles)) + "\n官网"
    links = []
    pos = 0
    for title, code in zip(titles, ("a", "b"), strict=True):
        label = title if inline_titles else "下载"
        start = text.index(label, pos)
        offset = len(text[:start].encode("utf-16-le")) // 2
        links.append(types.MessageEntityTextUrl(offset, len(label), "magnet:?xt=urn:btih:" + code * 40))
        pos = start + len(label)
    links.append(types.MessageEntityTextUrl(len(text[:-2].encode("utf-16-le")) // 2, 2, "https://studio.example.org/film"))
    peer = types.InputPeerChannel(442, 99)
    message = types.Message(id=7, peer_id=types.PeerChannel(442), date=datetime.now(UTC), message=text, entities=links)

    class Rpc:
        async def iter_dialogs(self):
            channel = types.Channel(id=442, title="Fixture", photo=types.ChatPhotoEmpty(), date=message.date, broadcast=True)
            yield SimpleNamespace(id=-1000000000442, entity=channel, input_entity=peer)

        async def iter_messages(self, entity, **kwargs):
            assert entity == peer
            yield message

    (found,) = await TelethonUser(Rpc(), 5, proxied=False).search_messages("442", "Film", 5)
    query = SearchQuery("movie", 42, "Film", None, 2024, (), (), (), (), (), ("magnet",), False)
    normalizer = ResourceNormalizer(media_client.runtime.secrets, owner_ref="library:default")
    hits = await normalizer.telegram(found, ResourceProvenance("tg_private", "Film", "442", "7", 1, None), query)
    assert [(hit.source_ref["infohash"], hit.evidence.title, bool(hit.evidence.episodes)) for hit in hits] == [
        ("a" * 40, "Other Film", False),
        ("b" * 40, "Film", True),
    ]


@pytest.mark.asyncio
async def test_private_hidden_links_without_offsets_leave_ambiguous_titles_unassigned(media_client):
    from domain.media_workflows.search import ResourceProvenance, SearchQuery
    from services.media_workflows.search.normalizer import ResourceNormalizer

    links = tuple("magnet:?xt=urn:btih:" + digit * 40 for digit in "ab")
    provenance = ResourceProvenance("tg_private", "Film", "442", "7", 1, None)
    query = SearchQuery("movie", 42, "Film", None, 2024, (), (), (), (), (), ("magnet",), False)
    normalizer = ResourceNormalizer(media_client.runtime.secrets, owner_ref="library:default")
    ambiguous = TelegramMessage(7, "Other Film 2022\nFilm 2024", links, None)
    assert not any(hit.evidence.episodes for hit in await normalizer.telegram(ambiguous, provenance, query))
    single = TelegramMessage(8, f"Film 2024\n{links[0]}", links, None)
    hits = await normalizer.telegram(single, provenance, query)
    assert len(hits) == 2 and all(hit.evidence.episodes for hit in hits)


def test_private_generic_anchor_preserves_caption_access_code_and_adjacent_raw_url():
    from integrations.media_workflows.tg_message_parser import parse_tg_resources, telegram_entity_lines

    share, magnet = "https://115.com/s/abc", "magnet:?xt=urn:btih:" + "b" * 40
    label = "点击下载"
    caption = f"🎬 Other Film 2022\n【{label}】 提取码：abcd\nFilm 2024\n{magnet}"
    offset = len(caption[: caption.index(label)].encode("utf-16-le")) // 2
    rows = parse_tg_resources(telegram_entity_lines(caption, [(offset, len(label), share)]))
    assert [(row["title"], row["url"], row["password"]) for row in rows] == [("🎬 Other Film 2022", share, "abcd"), ("Film 2024", magnet, None)]


@pytest.mark.asyncio
async def test_pansou_preserves_each_upstream_source_on_a_merged_candidate(media_client):
    from dataclasses import asdict

    from admin.routes_media_search import _Provenance
    from domain.media_workflows.search import SearchQuery
    from services.media_workflows.config import PansouConfig, SearchConfig, SearchSource
    from services.media_workflows.search.coordinator import SearchCoordinator
    from services.media_workflows.search.normalizer import ResourceNormalizer

    magnet = "magnet:?xt=urn:btih:" + "a" * 40
    upstreams = ("tg:channelA", "plugin:independent https://source.invalid/?passkey=private", "tg:channelA")

    async def get(url, params, timeout):
        rows = [{"url": magnet, "note": "Film 2024", "source": origin} for origin in upstreams]
        return httpx.Response(200, json={"code": 0, "data": {"total": len(rows), "merged_by_type": {"magnet": rows}}})

    config = SearchConfig(sources=[SearchSource(id="pansou", enabled=True)], pansou=PansouConfig(base_url="https://pansou.invalid"))
    source = PansouSource(config, ResourceNormalizer(media_client.runtime.secrets, owner_ref="library:default"), get=get)
    query = SearchQuery("movie", 42, "Film", None, 2024, (), (), (), (), (), ("magnet",), False)
    result = await SearchCoordinator(config, {"pansou": source}).search(query)
    (hit,) = result.hits
    provenance = [_Provenance.model_validate(asdict(item)).model_dump() for item in hit.provenance]
    assert [(item["query"], item.get("upstream_source")) for item in provenance] == [
        (query, source) for query in ("Film", "Film 2024") for source in ("tg:channelA", "plugin:independent")
    ]


_WRONG_MAGNET = f"magnet:?xt=urn:btih:{'a' * 40}"
_PRIVATE_MAGNET = f"magnet:?xt=urn:btih:{'b' * 40}&tr=https://tracker.invalid/private-passkey"
_QUARK_SHARE = "https://pan.quark.cn/s/fixture"


async def _forbidden_search_http(*args, **kwargs):
    pytest.fail("Search sent an uncontrolled HTTP request")


class _SearchUpstreams:
    """HTTP boundaries of the public Telegram, re0 and Pansou sources; each search request lands in calls."""

    def __init__(self, calls):
        self.calls = calls

    async def public_http(self, url, *, proxy, proxy_auth, timeout):
        parsed = urlsplit(url)
        assert (parsed.netloc, parsed.path) == ("t.me", "/s/publicfixture")
        params = parse_qs(parsed.query)
        assert params["q"] == ["custom keyword"]
        self.calls.append(("tg_public", params.get("before")))
        if "before" in params:
            return httpx.Response(200, text='<div class="tgme_channel_history"></div>')
        return httpx.Response(
            200,
            text='<div class="tgme_widget_message" data-post="publicfixture/12"><div class="tgme_widget_message_text">'
            f'Unrelated S01E01 1080p<br><a href="{_QUARK_SHARE}">链接</a><br><a href="{_WRONG_MAGNET}">链接</a></div></div>',
        )

    async def re0_http(self, method, url, *, headers, json):
        parsed = urlsplit(url)
        assert parsed.netloc == "re0.me" and headers["X-API-Key"] == "fixture-re0-key"
        if parsed.path == "/api/public/openapi/oauth/token":
            assert method == "POST" and json["code"] == "fixture-oauth-code"
            data = {"access_token": "fixture-bearer", "refresh_token": "fixture-refresh", "expires_in": 3600, "token_type": "Bearer", "scope": "query unlock"}
            return httpx.Response(200, json={"success": True, "data": data})
        if parsed.path == "/api/open/me":
            assert method == "GET" and headers["Authorization"] == "Bearer fixture-bearer"
            return httpx.Response(200, json={"success": True, "data": {"id": 42, "nickname": "fixture-account"}})
        if (method, parsed.path) != ("GET", "/api/open/resources/tv/42"):
            pytest.fail(f"Preview called an unexpected re0 operation: {method} {parsed.path}")
        assert headers["Authorization"] == "Bearer fixture-bearer"
        self.calls.append(("re0", parsed.path))
        rows = [
            {"slug": "re0-quark", "title": "Fixture S01E01", "pan_type": "quark", "is_unlocked": False, "unlock_points": 2},
            {"slug": "re0-locked", "title": "Fixture S01E01", "pan_type": "115", "is_unlocked": False, "unlock_points": 3},
        ]
        return httpx.Response(200, json={"success": True, "data": rows, "meta": {"total": len(rows)}})

    async def pansou_http(self, url, params, timeout):
        assert url == "https://pansou.invalid/api/search"
        assert params == {"kw": "custom keyword", "res": "merge", "src": "all", "refresh": "false", "cloud_types": "115,magnet"}
        self.calls.append(("pansou", params["cloud_types"]))
        return httpx.Response(502)


class _DianSdk:
    def __init__(self, calls):
        self.calls = calls

    async def account_identity(self, app):
        assert app.api_key == "fixture-dian-key"
        return "fixture-dian-account"

    async def request(self, app, path, params):
        if path != "/api/portal/openapi/list-shares":
            pytest.fail(f"Preview called an unexpected Point115 SDK operation: {path}")
        assert params == {"tmdb_id": 42, "media_type": "tv", "season": 1, "size": 50, "page": 1}
        self.calls.append(("dian115", path))
        return {
            "total": 2,
            "items": [
                {"share_id": "dian-unsupported", "share_kind": "offline", "offline_type": "ed2k", "is_unlocked": False},
                {"share_id": "dian-locked", "title": "Fixture S01E01", "share_kind": "115", "is_unlocked": False, "unlock_points": 2},
            ],
        }


class _PrivateTelegram:
    def __init__(self, calls):
        self.calls = calls

    @asynccontextmanager
    async def connect(self, credentials, session="", *, updates=False):
        assert (credentials.api_id, credentials.api_hash) == (123, "fixture-api-hash")
        assert session in ("", "fixture-session")
        yield self

    async def send_code(self, phone):
        assert phone == "+10000000000"
        return "fixture-code-hash"

    async def confirm_code(self, *, phone, code, code_hash):
        assert (phone, code, code_hash) == ("+10000000000", "12345", "fixture-code-hash")

    async def identity(self):
        return "••••0000"

    def session(self):
        return "fixture-session"

    async def search_messages(self, channel_id, keyword, limit, before):
        assert (channel_id, keyword, limit, before) == ("-10001", "custom keyword", 50, 0)
        self.calls.append(("tg_private", channel_id))
        return (TelegramMessage(7, "Fixture S01E01 1080p", (_QUARK_SHARE, _PRIVATE_MAGNET), 1_700_000_000_000),)


class _FixtureShowGateway:
    async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
        assert (media_type, tmdb_id) == ("tv", 42)
        return {"id": 42, "name": "Fixture", "first_air_date": "2024-01-01"}


@pytest.mark.asyncio
@pytest.mark.parametrize("max_candidates", (1, 8))
async def test_preview_searches_later_sources_after_wrong_media_fills_hit_budget(tmp_path, monkeypatch, max_candidates):
    calls = []
    order = ["tg_public", "dian115", "re0", "pansou", "tg_private", "crawler"]
    unlock = {"enabled": True, "max_points_per_run": 10, "max_unlocks_per_run": 2}
    upstreams = _SearchUpstreams(calls)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _forbidden_search_http)
    monkeypatch.setattr("integrations.media_workflows.search_sources.telegram_http_get", upstreams.public_http)
    monkeypatch.setattr(PansouSource, "_get", staticmethod(upstreams.pansou_http))
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    runtime = app.state.media_workflows

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime.search_sites.dian115_bindings["fixture"] = _DianSdk(calls)
        runtime.re0_account.api = HDHiveOpenAPI(verified_base_urls=("https://re0.me",), request=upstreams.re0_http)
        runtime.telegram._adapter = _PrivateTelegram(calls)
        runtime.search.catalog._gateway = _FixtureShowGateway()

        refs = {
            source: await runtime.secrets.put(values, purpose="search_credential", owner_ref=f"search:{source}", created_at_ms=wall_time_ms())
            for source, values in (
                ("dian115", {"api_key": "fixture-dian-key"}),
                ("re0", {"app_secret": "fixture-re0-key"}),
                ("tg_private", {"api_hash": "fixture-api-hash"}),
            )
        }
        config = {
            "sources": [{"id": source, "enabled": source != "crawler"} for source in reversed(order)],
            "max_hits": 1,
            "max_candidates": max_candidates,
            "max_keywords": 1,
            "max_pages": 2,
            "tg": {"channels": [{"channel_id": "publicfixture"}, {"channel_id": "-10001", "access": "private"}]},
            "tg_private": {"api_id": 123, "credential_ref": refs["tg_private"]},
            "dian115": {"sdk_binding_ref": "fixture", "credential_ref": refs["dian115"], "unlock": unlock},
            "re0": {
                "base_url": "https://re0.me",
                "client_id": "fixture-client",
                "redirect_uri": "https://app.invalid/oauth",
                "credential_ref": refs["re0"],
                "unlock": unlock,
            },
            "pansou": {"base_url": "https://pansou.invalid"},
        }
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(tx, 1, {"search": config}, "test", credential_command=True)
            await tx.execute(
                """INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms,verified_at_ms)
                   VALUES('target','pan115','test','placeholder','verified',1,1)""",
            )
            await tx.execute(
                """INSERT INTO mw_subscriptions(subscription_id,owner_key,created_by,created_origin,media_type,tmdb_id,title,binding_id,
                   target_root_id,selection_json,policy_json,lifecycle,completion,created_at_ms,updated_at_ms)
                   VALUES('sub','library:default','a','admin_api','tv',42,'Fixture','target','0',?,?,'paused','unknown',1,1)""",
                (json.dumps({"mode": "explicit", "seasons": [1]}), json.dumps({"search_sources": order, "search_keywords": ["custom keyword"]})),
            )

        actor = "admin:media-admin"
        challenge = await runtime.telegram.start_phone(actor, "phone", 1, "+10000000000")
        linked = await runtime.telegram.confirm_code(actor, "phone-code", challenge["challenge_id"], challenge["revision"], "12345")
        assert linked["state"] == "succeeded"
        auth = await runtime.re0_account.authorize(actor, "oauth", 1)
        state = parse_qs(urlsplit(auth["authorization_url"]).query)["state"][0]
        linked = await runtime.re0_account.confirm(actor, "oauth-code", auth["challenge_id"], 1, "fixture-oauth-code", state)
        assert linked["state"] == "ready"

        preview_url = "/api/media/subscriptions/sub/search"
        request = {"json": {"expected_revision": 1}, "headers": {"Idempotency-Key": "preview"}}
        response = await client.post(preview_url, **request)
        assert response.status_code == 202, response.text
        job_id = response.json()["data"]["job_id"]
        assert await runtime.run_once(runtime.jobs.clock())
        root = f"/api/media/search-results/{job_id}"
        result = (await client.get(root)).json()["data"]
        assert calls == [
            ("tg_public", None),
            ("tg_public", ["12"]),
            ("dian115", "/api/portal/openapi/list-shares"),
            ("re0", "/api/open/resources/tv/42"),
            ("pansou", "115,magnet"),
            ("tg_private", "-10001"),
        ], result
        assert (result["job_state"], result["search_status"], result["truncated"]) == ("partial_success", "partial", True)
        # 部分完成要说清是哪个来源没搜完，不能只给占位码 JOB_PARTIAL_SUCCESS
        assert (await client.get(f"/api/media/jobs/{job_id}")).json()["data"]["error"] == {
            "code": "PANSOU_HTTP_ERROR",
            "message": "5 个来源里有 1 个没有完整返回结果",
        }
        assert result["effective_sources"] == order[:-1]
        assert [(row["source_id"], row["status"], row["hits_count"], row["requests"], row["pages"]) for row in result["source_outcomes"]] == [
            ("tg_public", "success", 1, 2, 2),
            ("dian115", "success", 1, 1, 1),
            ("re0", "success", 1, 1, 1),
            ("pansou", "failed", 0, 1, 0),
            ("tg_private", "success", 1, 1, 1),
            ("crawler", "skipped", 0, 0, 0),
        ]
        assert result["source_outcomes"][3]["error_code"] == "PANSOU_HTTP_ERROR"
        assert result["source_outcomes"][5]["error_code"] == "SOURCE_DISABLED"
        assert result["counts"]["hits"] == 1
        page = await client.get(root + "/candidates")
        candidate, *other_candidates = page.json()["data"]["items"]
        assert (candidate["decision"], candidate["resource_kind"], candidate["source_hint"]) == ("accepted", "magnet", "tg_private")
        assert candidate["provenance"][0]["message_id"] == "7" and candidate["secret_configured"]
        assert candidate["media"]["episodes"] == [{"media_type": "tv", "tmdb_id": 42, "season": 1, "episode": 1}]
        if max_candidates == 1:
            assert other_candidates == []
        else:
            assert {row["source_hint"]: (row["decision"], row["reason_code"], row["estimated_unlock_cost"]) for row in other_candidates} == {
                "tg_public": ("rejected", "MEDIA_TITLE_MISMATCH", None),
                "dian115": ("review", "RESOURCE_ACCESS_REQUIRED", 2),
                "re0": ("review", "RESOURCE_ACCESS_REQUIRED", 3),
            }

        steps = await runtime.db.fetchall("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key LIKE 'source.%' ORDER BY ordinal", (job_id,))
        assert [json.loads(step["checkpoint_json"])["outcome"] for step in steps] == result["source_outcomes"]

        replay = await client.post(preview_url, **request)
        assert replay.json()["data"]["job_id"] == job_id
        assert not await runtime.run_once(runtime.jobs.clock())
        assert len(calls) == 6
        assert not drive.calls
        assert not await runtime.db.fetchall("SELECT kind FROM mw_operation_receipts")
        assert not await runtime.db.fetchall("SELECT * FROM mw_outbox")
        (job,) = await runtime.db.fetchall("SELECT kind,result_json FROM mw_jobs")
        assert job["kind"] == "subscription.search"
        for secret in ("magnet:?", "private-passkey", "fixture-session", "fixture-bearer", "fixture-dian-key"):
            assert secret not in job["result_json"] and secret not in page.text


@pytest.mark.asyncio
@pytest.mark.parametrize(("max_hits", "same_magnet"), [(1, False), (2, False), (1, True)])
async def test_pansou_preview_searches_later_keywords_after_low_quality_hits(tmp_path, monkeypatch, max_hits, same_magnet):
    calls = []

    async def pansou_http(url, params, timeout):
        keyword = params["kw"]
        calls.append(keyword)
        versions = {"作品": (("a", 1080), ("b", 720)), "Show": ((("a" if same_magnet else "c"), 2160),)}
        rows = [{"url": f"magnet:?xt=urn:btih:{digit * 40}", "note": f"Show.S01E01.{resolution}p"} for digit, resolution in versions[keyword]]
        for row in rows:
            row["source"] = "tg:channelA" if keyword == "作品" else "plugin:independent"
        return httpx.Response(200, json={"code": 0, "data": {"total": len(rows), "merged_by_type": {"magnet": rows}}})

    class TmdbGateway:
        async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
            return {"id": 42, "name": "Show", "first_air_date": "2024-01-01"}

    monkeypatch.setattr(PansouSource, "_get", staticmethod(pansou_http))
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    runtime = app.state.media_workflows

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/media/") as client:
        monkeypatch.setattr(runtime.search.catalog, "_gateway", TmdbGateway())

        async def command(method, route, body, status):
            response = await client.request(method, route, json=body, headers={"Idempotency-Key": route})
            assert response.status_code == status, response.text
            return response.json()["data"]

        config = (await client.get("config")).json()["data"]
        search = {
            "sources": [{"id": "pansou", "enabled": True}],
            "pansou": {"base_url": "https://pansou.invalid"},
            "max_keywords": 2,
            "max_hits": max_hits,
        }
        await command("PATCH", "config", {"expected_revision": config["revision"], "patch": {"search": search}}, 200)
        binding = await runtime.library.confirm_binding(None, "fixture", "test:115")
        created = await command(
            "POST",
            "subscriptions",
            {
                "media_type": "tv",
                "tmdb_id": 42,
                "title": "Show",
                "target": {"binding_id": binding.binding_id, "root_id": "0"},
                "selection": {"mode": "explicit", "seasons": [1]},
                "policy": {"search_keywords": ["作品", "Show"], "quality": {"min_resolution": "2160p"}},
                "run_immediately": False,
            },
            201,
        )
        sub = created["subscription"]
        drive.calls.clear()
        receipt = await command("POST", f"subscriptions/{sub['subscription_id']}/search", {"expected_revision": sub["revision"]}, 202)
        assert await runtime.run_once(runtime.jobs.clock())
        result = f"search-results/{receipt['job_id']}"
        summary = (await client.get(result)).json()["data"]
        assert calls == ["作品", "Show"], summary
        assert summary["truncated"]
        (source,) = summary["source_outcomes"]
        assert (source["requests"], source["pages"], source["hits_count"]) == (2, 2, max_hits)
        page = (await client.get(result + "/candidates")).json()["data"]
        winner, *rejected = page["items"]
        assert winner["decision"] == "accepted"
        assert winner["media"]["quality"]["resolution"] == "2160p"
        assert [origin["query"] for origin in winner["provenance"]] == (["Show", "作品"] if same_magnet else ["Show"])
        assert [origin["upstream_source"] for origin in winner["provenance"]] == (
            ["plugin:independent", "tg:channelA"] if same_magnet else ["plugin:independent"]
        )
        assert [item["reason_code"] for item in rejected] == ["QUALITY_RESOLUTION_BELOW_MINIMUM"] * (max_hits - 1)
        assert not drive.calls


@pytest.mark.asyncio
async def test_source_unlock_readiness_requires_verified_identity_scope_and_budget(tmp_path, monkeypatch):
    point_account = "stable-point-account"
    oauth_scope = "query"
    external = []

    class PointSdk:
        async def account_identity(self, application):
            assert application.api_key == "fixture-point-key"
            external.append("point-identity")
            return point_account

        async def request(self, application, path, params):
            pytest.fail(f"Source capability made a resource request: {path}")

    async def hdhive_call(method, url, *, headers, json):
        path = urlsplit(url).path
        external.append(path)
        if path == "/api/public/openapi/oauth/token" and method == "POST":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {
                        "access_token": "fixture-token",
                        "token_type": "Bearer",
                        "expires_in": 3600,
                        "scope": oauth_scope,
                    },
                },
            )
        if path == "/api/open/me" and method == "GET":
            return httpx.Response(200, json={"success": True, "data": {"id": 42}})
        pytest.fail(f"Unexpected HDHive request: {method} {path}")

    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected real external HTTP transport")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", forbidden)
    path = tmp_path / "readiness.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True)
    runtime = app.state.media_workflows

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        budget = {"enabled": True, "max_points_per_run": 0, "max_unlocks_per_run": 1}
        refs = {
            source: await runtime.secrets.put(data, purpose="search_credential", owner_ref=f"search:{source}", created_at_ms=wall_time_ms())
            for source, data in (("dian115", {"api_key": "fixture-point-key"}), ("re0", {"app_secret": "fixture-hive-secret"}))
        }
        config_revision = 1

        async def update(search):
            nonlocal config_revision
            async with runtime.db.transaction() as tx:
                result = await runtime.config.update_in(tx, config_revision, {"search": search}, "test", credential_command=True)
            config_revision = result["revision"]

        async def statuses():
            response = await client.get("/api/media/search/sources")
            assert response.status_code == 200, response.text
            return {row["id"]: row for row in response.json()["data"]["items"]}

        async def authorize(key):
            actor = "admin:media-admin"
            before = await runtime.re0_account.status()
            challenge = await runtime.re0_account.authorize(actor, key, before["account_revision"])
            state = parse_qs(urlsplit(challenge["authorization_url"]).query)["state"][0]
            account = await runtime.re0_account.confirm(actor, key + "-confirm", challenge["challenge_id"], 1, "fixture-code", state)
            assert account["state"] == "ready"

        enabled = [{"id": "dian115", "enabled": True}, {"id": "re0", "enabled": True}]
        await update(
            {
                "sources": enabled,
                "dian115": {"credential_ref": refs["dian115"], "sdk_binding_ref": "fixture", "unlock": budget},
                "re0": {"client_id": "fixture-client", "credential_ref": refs["re0"], "redirect_uri": "https://example.test/callback", "unlock": budget},
            }
        )
        missing = await statuses()
        assert (missing["dian115"]["reason"], missing["re0"]["reason"]) == ("SEARCH_SDK_REQUIRED", "SEARCH_PROTOCOL_UNVERIFIED")
        assert not missing["dian115"]["unlock_ready"] and not missing["re0"]["unlock_ready"] and not external

        runtime.search_sites.dian115_bindings["fixture"] = PointSdk()
        runtime.re0_account.api = HDHiveOpenAPI(verified_base_urls=("https://re0.me",), request=hdhive_call)
        await update({"re0": {"base_url": "https://re0.me"}})
        await authorize("query-only")
        external.clear()
        assert (await client.get("/api/media/capabilities")).status_code == 200
        assert not external
        query_only = await statuses()
        assert query_only["dian115"]["unlock_ready"] and query_only["re0"]["available"]
        assert not query_only["re0"]["unlock_ready"]
        assert external == ["point-identity"]

        oauth_scope = "query unlock"
        await authorize("grant-unlock")
        external.clear()
        ready = await statuses()
        assert ready["dian115"]["unlock_ready"] and ready["re0"]["unlock_ready"]
        assert not ready["manual"]["unlock_ready"]
        assert external == ["point-identity"]

        point_account = None
        no_identity = await statuses()
        assert no_identity["dian115"]["available"] and not no_identity["dian115"]["unlock_ready"]
        assert no_identity["re0"]["unlock_ready"]
        await update({"re0": {"unlock": {"max_unlocks_per_run": 0}}, "dian115": {"unlock": {"enabled": False}}})
        external.clear()
        exhausted = await statuses()
        assert not exhausted["re0"]["unlock_ready"] and not exhausted["dian115"]["unlock_ready"] and not external

        await update({"sources": [{**source, "enabled": False} for source in enabled], "re0": {"unlock": budget}, "dian115": {"unlock": budget}})
        disabled = await statuses()
        assert not disabled["dian115"]["unlock_ready"] and not disabled["re0"]["unlock_ready"] and not external
        assert not await runtime.db.fetchall("SELECT 1 FROM mw_operation_receipts WHERE kind='resource.unlock'")


@pytest.mark.asyncio
async def test_source_failures_and_restored_plan_across_reopen(tmp_path, monkeypatch):
    path = tmp_path / "search.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    calls = []

    async def pansou(url, params, timeout):
        calls.append((url, params["kw"]))
        rows = [{"note": "Fixture 2025", "url": "magnet:?xt=urn:btih:" + char * 40} for char in "ab"]
        return httpx.Response(200, json={"code": 0, "data": {"total": 2, "merged_by_type": {"magnet": rows}}})

    monkeypatch.setattr(PansouSource, "_get", staticmethod(pansou))

    @asynccontextmanager
    async def session():
        app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.test") as client:
            runtime = app.state.media_workflows
            runtime.search.catalog = None
            yield client, runtime

    async def configure(client, entries):
        current = (await client.get("/api/media/config")).json()["data"]
        patch = {"sources": [{"id": name, "enabled": enabled} for name, enabled in entries], "pansou": {"base_url": "https://fixture.invalid"}}
        updated = await client.patch(
            "/api/media/config",
            json={"expected_revision": current["revision"], "patch": {"search": patch}},
            headers={"Idempotency-Key": str(current["revision"])},
        )
        assert updated.status_code == 200, updated.text

    async def queue(client, key):
        response = await client.post("/api/media/subscriptions/sub/search", json={"expected_revision": 1}, headers={"Idempotency-Key": key})
        assert response.status_code == 202, response.text
        return response.json()["data"]["job_id"]

    async with session() as (client, runtime):
        await configure(client, [("crawler", False), ("tg_public", True)])
        async with runtime.db.transaction() as tx:
            await tx.execute(
                "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
                "VALUES('target','pan115','fixture','fake','verified',1)"
            )
            await tx.execute(
                """INSERT INTO mw_subscriptions(subscription_id,owner_key,created_by,created_origin,media_type,tmdb_id,title,binding_id,
                   target_root_id,selection_json,policy_json,lifecycle,completion,created_at_ms,updated_at_ms)
                   VALUES('sub','library:default','admin','admin_api','movie',42,'Fixture','target','0',?,?,'paused','unknown',1,1)""",
                (json.dumps({"mode": "all"}), json.dumps({"search_sources": ["crawler", "tg_public", "pansou"]})),
            )
        unavailable = await queue(client, "unavailable")
        await configure(client, [("pansou", True), ("manual", True)])

    async with session() as (client, runtime):
        registry = (await client.get("/api/media/search/sources")).json()["data"]["items"]
        assert [row["id"] for row in registry if row["in_plan"]] == ["pansou", "manual"]
        assert await runtime.run_once(runtime.jobs.clock())
        failed = (await client.get("/api/media/search-results/" + unavailable)).json()["data"]
        assert failed["effective_sources"] == ["tg_public"] and calls == []
        assert [(r["source_id"], r["status"], r["error_code"]) for r in failed["source_outcomes"]] == [
            ("crawler", "skipped", "SOURCE_DISABLED"),
            ("tg_public", "not_configured", "TELEGRAM_CHANNELS_NOT_CONFIGURED"),
            ("pansou", "skipped", "SOURCE_REMOVED"),
        ]
        job = (await client.get("/api/media/jobs/" + unavailable)).json()["data"]
        assert (failed["search_status"], job["error"]["code"]) == ("failed", "TELEGRAM_CHANNELS_NOT_CONFIGURED")
        restored = await queue(client, "restored")
        assert await runtime.run_once(runtime.jobs.clock())
        result_url = "/api/media/search-results/" + restored
        restored_result = (await client.get(result_url)).json()["data"]
        assert (restored_result["effective_sources"], restored_result["search_status"]) == (["pansou"], "success")
        assert calls == [("https://fixture.invalid/api/search", "Fixture")]
        page = (await client.get(result_url + "/candidates", params={"limit": 1})).json()["data"]
        assert page["total"] == 2 and page["next_cursor"]
        await configure(client, [])
        empty = await queue(client, "empty")
        assert await runtime.run_once(runtime.jobs.clock())
        inactive = (await client.get("/api/media/search-results/" + empty)).json()["data"]
        assert (inactive["effective_sources"], inactive["search_status"]) == ([], "not_configured")
        assert (await client.get("/api/media/jobs/" + empty)).json()["data"]["error"]["code"] == "SEARCH_NOT_CONFIGURED"

    async with session() as (client, _):
        tail = (await client.get(result_url + "/candidates", params={"cursor": page["next_cursor"], "limit": 1})).json()["data"]
        assert len(tail["items"]) == 1 and tail["items"][0]["candidate_id"] != page["items"][0]["candidate_id"] and tail["next_cursor"] is None
        wrong_filter = await client.get(result_url + "/candidates", params={"cursor": page["next_cursor"], "resource_kind": "magnet"})
        assert wrong_filter.status_code == 422 and wrong_filter.json()["error"]["code"] == "VALIDATION_ERROR" and len(calls) == 1
