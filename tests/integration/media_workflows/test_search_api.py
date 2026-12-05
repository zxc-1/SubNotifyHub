import json
from collections import Counter
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from admin.routes_base import get_admin_user
from domain.media_workflows.jobs import JobCommand
from domain.media_workflows.models import CommandContext
from domain.media_workflows.search import ResourceProvenance, SourceOutcome
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.secrets import SecretsStore
from tests.media_workflows_support import advance_job


@pytest.mark.asyncio
async def test_preview_freezes_results_and_source_credential_commands_are_private(tmp_path):
    from admin.routes_media_search import router
    from application.usecases.media_workflows.search import SearchUsecase
    from integrations.media_workflows.search_sources import BuiltinSearchSources

    path = tmp_path / "media.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    config, jobs, requests, secrets = ConfigStore(db), JobStore(db), IdempotencyStore(db, vault), SecretsStore(db, vault)
    instance = await config.backend_identity()
    magnet = "magnet:?xt=urn:btih:" + "1" * 40 + "&tr=https://tracker.invalid/private-passkey"

    class Source:
        def __init__(self, normalizer):
            self.normalizer = normalizer

        async def discover(self, query, words, deadline_ms):
            p = ResourceProvenance("pansou", words[0], None, None, 1, None)
            hit = await self.normalizer.normalize(magnet, "Example 2025", None, query, p)
            return SourceOutcome("pansou", "success", (hit,), 1, 1, False, None, None, {})

    async def adapters(config, normalizer):
        return {"pansou": Source(normalizer)}

    class Catalog:
        async def details(self, media_type, tmdb_id):
            assert (media_type, tmdb_id) == ("movie", 9)
            return {"id": 9, "media_type": "movie", "title": "Example", "release_date": "2025-01-01"}

    pool_state = [None]

    async def crawler_pool():
        return pool_state[0]

    search = SearchUsecase(
        config,
        jobs,
        requests,
        secrets,
        builtin_sources=BuiltinSearchSources(secrets),
        extra_source_factory=adapters,
        catalog=Catalog(),
        crawler_pool=crawler_pool,
    )
    registry = JobRegistry()
    search.register(registry)
    runtime = SimpleNamespace(search=search, backend_instance_id=instance, require_ready=lambda: None)
    app = FastAPI()
    app.state.media_workflows = runtime
    app.dependency_overrides[get_admin_user] = lambda: "admin"
    app.include_router(router)

    try:
        async with db.transaction() as tx:
            await config.update_in(tx, 1, {"search": {"sources": [{"id": "pansou", "enabled": True}], "pansou": {"base_url": "http://pansou.invalid"}}}, "test")
            await tx.execute(
                """INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms,verified_at_ms)
                   VALUES('target','pan115','test','placeholder','verified',1,1)""",
            )
            await tx.execute(
                """INSERT INTO mw_subscriptions(subscription_id,owner_key,created_by,created_origin,media_type,tmdb_id,title,binding_id,
                   target_root_id,selection_json,policy_json,lifecycle,completion,created_at_ms,updated_at_ms)
                   VALUES('sub','library:default','a','admin_api','movie',9,'Example','target','0','{"mode":"all"}',?,'paused','unknown',1,1)""",
                (json.dumps({"search_sources": ["pansou"]}),),
            )

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            sources = (await client.get("/api/media/search/sources")).json()["data"]["items"]
            assert len(sources) == 7 and next(row for row in sources if row["id"] == "pansou")["available"]
            assert next(row for row in sources if row["id"] == "tg_public")["in_plan"] is False
            assert next(row for row in sources if row["id"] == "crawler")["reason"] == "CRAWLER_POOL_UNAVAILABLE"
            pool_state[0] = object()
            refreshed = (await client.get("/api/media/search/sources")).json()["data"]["items"]
            assert next(row for row in refreshed if row["id"] == "crawler")["available"]
            preview = await client.post("/api/media/subscriptions/sub/search", json={"expected_revision": 1}, headers={"Idempotency-Key": "s1"})
            assert preview.status_code == 202
            job_id = preview.json()["data"]["job_id"]
            root = f"/api/media/search-results/{job_id}"
            assert (await client.get(root)).json()["data"]["complete"] is False
            assert (await client.get(root + "/candidates")).status_code == 409
            runner = JobRunner(jobs, registry, worker_id="search-test", lease_ms=120_000, heartbeat_ms=20_000)
            assert await runner.run_once(wall_time_ms())
            page = await client.get(root + "/candidates")
            assert page.status_code == 200
            candidate = page.json()["data"]["items"][0]
            assert candidate["resource_kind"] == "magnet" and candidate["provider_id"] is None
            assert candidate["secret_configured"]
            assert candidate["verification_stage"] == "post_download" and candidate["decision"] == "accepted"
            assert "private-passkey" not in page.text
            assert "magnet:?" not in str(await db.fetchall("SELECT result_json FROM mw_jobs"))

            manual_ref = await secrets.put({"url": magnet, "password": None}, purpose="share_access", owner_ref="sub", created_at_ms=wall_time_ms())
            manual_source = {"source_id": "link", "secret_ref": manual_ref, "title": "Example 2025", "revision": 1}
            await db.execute("UPDATE mw_subscriptions SET manual_sources_json=? WHERE subscription_id='sub'", (json.dumps([manual_source]),))
            context = CommandContext("admin:a", "admin_api", "request", "trace", instance)
            manual_job = await jobs.create(
                JobCommand(
                    "subscription.search",
                    "sub",
                    "recheck",
                    {
                        "mode": "source_recheck",
                        "subscription_id": "sub",
                        "subscription_revision": 1,
                        "subscription": {
                            "media_type": "movie",
                            "tmdb_id": 9,
                            "title": "Example",
                            "selection": {"mode": "all"},
                            "policy": {"year": 2025},
                            "manual_sources": [manual_source],
                        },
                        "source_id": "link",
                        "source_revision": 1,
                    },
                    2,
                    "library:default",
                    context,
                )
            )
            assert await runner.run_once(wall_time_ms())
            saved = await db.fetchone("SELECT manual_sources_json FROM mw_subscriptions WHERE subscription_id='sub'")
            assert json.loads(saved[0])[0]["validation_state"] == "valid"
            assert (await jobs.get(manual_job.job_id))["state"] == "succeeded"

            url = "/api/media/search/credentials/tg_private"
            first = await client.post(url, json={"expected_revision": 2, "secret": {"api_hash": "0" * 32}}, headers={"Idempotency-Key": "creds-a"})
            assert first.status_code == 200 and first.json()["data"]["revision"] == 3
            assert "0" * 32 not in first.text
            ref = (await config.get())["values"]["search"]["tg_private"]["credential_ref"]
            next_ = await client.post(
                url,
                json={"expected_revision": 3, "secret": {"proxy_auth": {"username": "foo", "password": "private-proxy"}}},
                headers={"Idempotency-Key": "creds-b"},
            )
            assert next_.status_code == 200
            new_ref = (await config.get())["values"]["search"]["tg_private"]["credential_ref"]
            assert ref != new_ref
            record = await secrets.get(new_ref, purpose="search_credential", owner_ref="search:tg_private", now_ms=wall_time_ms())
            assert record["api_hash"] == "0" * 32
            revoke = await client.post(url + "/revoke", json={"expected_revision": 4, "secret_ref": ref}, headers={"Idempotency-Key": "revoke-a"})
            assert revoke.status_code == 200
            assert (await config.get())["values"]["search"]["tg_private"]["credential_ref"] == new_ref
            assert "private-proxy" not in str(await db.fetchall("SELECT response_json FROM mw_idempotency"))
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("max_attempted", "manual_code", "expire_after_first", "expected_calls"),
    [
        (2, "chosen", False, ["chosen", "first"]),
        (1, "chosen", False, ["chosen"]),
        (2, "second", False, ["second", "first"]),
        (2, "first", False, ["first", "second"]),
        (2, "chosen", True, ["chosen"]),
    ],
    ids=["manual-after-quota", "shared-attempt-limit", "merged-after-quota", "merged-before-quota", "shared-deadline"],
)
async def test_manual_validation_shares_attempts_but_not_discovery_quota(tmp_path, monkeypatch, max_attempted, manual_code, expire_after_first, expected_calls):
    from application.usecases.media_workflows import search as search_module
    from integrations.media_workflows.credentials import credential_ref
    from integrations.media_workflows.pansou import PansouSource
    from integrations.media_workflows.share_sources import ShareSources
    from tests.media_workflows_fake_drive import FakeDrive
    from tests.media_workflows_support import build_test_app

    discovered = ["first", "second"]
    sources_by_code = {code: ("pansou",) for code in discovered}
    sources_by_code[manual_code] = (*sources_by_code.get(manual_code, ()), "manual")
    calls = []
    elapsed_ms = 0

    async def pansou_get(url, params, timeout):
        rows = [{"url": f"https://115.com/s/{code}", "note": "Fixture Film 2024"} for code in discovered]
        return httpx.Response(200, json={"code": 0, "data": {"total": len(rows), "merged_by_type": {"115": rows}}})

    async def share_page(_self, credential, parent_id, cursor):
        nonlocal elapsed_ms
        assert (parent_id, cursor) == ("0", None)
        calls.append(credential["share_code"])
        if expire_after_first:
            elapsed_ms = 120_000
        return [{"id": "1", "name": "Fixture Film.2024.mkv", "is_dir": False, "size": 100}], None, True

    monkeypatch.setattr(PansouSource, "_get", staticmethod(pansou_get))
    monkeypatch.setattr(ShareSources, "page", share_page)
    monkeypatch.setattr(search_module, "wall_time_ms", lambda: wall_time_ms() + elapsed_ms)
    path = tmp_path / "search.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/media/") as client:
        runtime = app.state.media_workflows
        monkeypatch.setattr(runtime.catalog, "details", AsyncMock(return_value={"title": "Fixture Film", "release_date": "2024-01-01"}))
        binding = await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))

        async def command(method, route, data, status):
            response = await client.request(method, route, json=data, headers={"Idempotency-Key": route})
            assert response.status_code == status, response.text
            return response.json()["data"]

        config = (await client.get("config")).json()["data"]
        search = {
            "sources": [{"id": "pansou", "enabled": True}, {"id": "manual", "enabled": True}],
            "pansou": {"base_url": "https://search.example.test"},
            "max_keywords": 1,
            "validation": {"max_valid_discovered": 1, "max_attempted": max_attempted, "interval_seconds": 0},
        }
        await command("PATCH", "config", {"expected_revision": config["revision"], "patch": {"search": search}}, 200)
        created = await command(
            "POST",
            "subscriptions",
            {"media_type": "movie", "tmdb_id": 9, "title": "Fixture Film", "target": {"binding_id": binding.binding_id, "root_id": "0"}},
            201,
        )
        subscription = created["subscription"]
        root = f"subscriptions/{subscription['subscription_id']}"
        added = await command("POST", root + "/sources", {"url": f"https://115.com/s/{manual_code}", "expected_revision": subscription["revision"]}, 200)
        receipt = await command("POST", root + "/search", {"expected_revision": added["revision"]}, 202)
        assert await runtime.run_once(runtime.jobs.clock())
        result = f"search-results/{receipt['job_id']}"
        summary = (await client.get(result)).json()["data"]
        assert summary["effective_sources"] == ["manual", "pansou"]
        assert [(source["status"], source["hits_count"]) for source in summary["source_outcomes"]] == [("success", 1), ("success", 2)]
        rows = []
        params = {"limit": 1}
        for _ in sources_by_code:
            page = (await client.get(result + "/candidates", params=params)).json()["data"]
            (row,) = page["items"]
            rows.append(row)
            if page["next_cursor"] is None:
                break
            params["cursor"] = page["next_cursor"]
        assert page["next_cursor"] is None
        assert len({row["candidate_id"] for row in rows}) == len(sources_by_code)
        assert calls == expected_calls
        assert summary["counts"]["accepted"] == len(expected_calls)
        assert summary["counts"].get("validation_unchecked", 0) == len(sources_by_code) - len(expected_calls)
        expected = Counter()
        for code, sources in sources_by_code.items():
            sources = tuple(sorted(sources, key=lambda source: source != "manual"))
            if code in expected_calls:
                expected[sources, "accepted", None] += 1
            else:
                expected[sources, "review", "SEARCH_VALIDATION_BUDGET_EXCEEDED"] += 1
        actual = Counter((tuple(origin["source_id"] for origin in row["provenance"]), row["decision"], row["reason_code"]) for row in rows)
        assert actual == expected


@pytest.mark.asyncio
async def test_empty_aliyun_share_is_reported_and_can_recover_through_subscription_routes(tmp_path, monkeypatch):
    from domain.netdisk_connections.models import CredentialPayload
    from integrations.media_workflows.credentials import credential_ref
    from services.netdisk_rapid.facade import NetdiskRapidFacade
    from services.netdisk_rapid.native.providers.aliyun import AliyunNativeSourceProvider
    from services.netdisk_rapid.native.registry import NativeProviderRegistry
    from services.netdisk_rapid.provider_detector import ShareProviderDetector
    from services.netdisk_rapid.share_lister import RapidShareLister
    from tests.media_workflows_fake_drive import FakeDrive
    from tests.media_workflows_support import build_test_app

    listing = {"": (200, {"items": [], "next_marker": ""})}
    markers = []

    @asynccontextmanager
    async def credential(provider, *, capability):
        assert (provider, capability) == ("aliyun", "share_read")
        yield CredentialPayload(values={"access_token": "fixture-access"}, principal_key="fixture")

    def aliyun_http(request):
        assert (request.method, request.url.host) == ("POST", "api.alipan.com")
        assert request.headers["authorization"] == "Bearer fixture-access"
        body = json.loads(request.content)
        assert body["share_id"] == "fixture"
        if request.url.path == "/v2/share_link/get_share_token":
            return httpx.Response(200, json={"share_token": "fixture-share"})
        assert request.url.path == "/adrive/v3/file/list", request.url
        assert request.headers["x-share-token"] == "fixture-share" and body["parent_file_id"] == "root"
        markers.append(body["marker"])
        status, payload = listing[body["marker"]]
        return httpx.Response(status, json=payload)

    async def reject_unmocked_network(*_args, **_kwargs):
        pytest.fail("Unmocked network request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reject_unmocked_network)
    path = tmp_path / "empty-share.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    runtime = app.state.media_workflows

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(aliyun_http)) as aliyun,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/media/") as client,
    ):
        provider = AliyunNativeSourceProvider(http_client=aliyun, credential_resolver=SimpleNamespace(get_default_credential=credential))
        registry = NativeProviderRegistry((provider,))
        lister = RapidShareLister(detector=ShareProviderDetector(), provider_bridges={}, dynamic_manager=None, native_registry=registry)
        runtime.rapid = SimpleNamespace(source_registry=registry, facade=NetdiskRapidFacade(None, None, share_lister=lister))

        async with app.router.lifespan_context(app):
            monkeypatch.setattr(runtime.catalog, "details", AsyncMock(return_value={"id": 9, "title": "Fixture Film", "release_date": "2024-01-01"}))
            binding = await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))

            async def request(method, route, body=None, *, status=200, key=None):
                headers = {"Idempotency-Key": key or route} if body is not None else None
                response = await client.request(method, route, json=body, headers=headers)
                assert response.status_code == status, response.text
                return response.json()["data"]

            config = await request("GET", "config")
            await request("PATCH", "config", {"expected_revision": config["revision"], "patch": {"search": {"sources": [{"id": "manual", "enabled": True}]}}})
            created = await request(
                "POST",
                "subscriptions",
                {
                    "media_type": "movie",
                    "tmdb_id": 9,
                    "title": "Fixture Film",
                    "target": {"binding_id": binding.binding_id, "root_id": "0"},
                    "lifecycle": "paused",
                    "policy": {"enable_rapid": True, "search_sources": ["manual"]},
                },
                status=201,
            )
            subscription = created["subscription"]
            root = f"subscriptions/{subscription['subscription_id']}"
            added = await request("POST", root + "/sources", {"url": "https://www.alipan.com/s/fixture", "expected_revision": subscription["revision"]})
            source_id = added["source"]["source_id"]
            active = await request("POST", root + "/resume", {"expected_revision": added["revision"]})
            revision = {"expected_revision": active["revision"]}

            async def job(path, key):
                receipt = await request("POST", root + path, revision, status=202, key=key)
                await advance_job(runtime.runner, runtime.jobs, receipt["job_id"])
                return await request("GET", f"jobs/{receipt['job_id']}")

            async def source_state():
                (source,) = (await request("GET", root + "/sources"))["items"]
                assert source["source_id"] == source_id and source["revision"] == 1
                return source["validation_state"], source["reason"]

            async def candidates(preview):
                return (await request("GET", f"search-results/{preview['job_id']}/candidates"))["items"]

            preview = await job("/search", "preview-empty")
            run = await job("/run", "run-empty")
            revalidate = f"/sources/{source_id}/revalidate"
            empty = await job(revalidate, "verify-empty")
            empty_state = await source_state()
            listing.update(
                {
                    "": (200, {"items": [], "next_marker": "next"}),
                    "next": (200, {"items": [{"file_id": "file-1", "name": "Fixture Film.2024.mkv", "type": "file", "size": 100}], "next_marker": ""}),
                }
            )
            recovered = await job(revalidate, "verify-recovered")
            recovered_preview = await job("/search", "preview-recovered")

            def decision(rows):
                return [(row["provider_id"], row["source_hint"], row["decision"], row["reason_code"]) for row in rows]

            assert markers == ["", "", "", "", "next", "", "next"]
            assert preview["state"] == "succeeded" and preview["result"]["selection_status"] == "complete"
            assert run["state"] == "succeeded" and run["result"]["outcome"] == "no_update" and run["result"]["search"]["selection_status"] == "complete"
            assert empty["error"] is None
            assert (await source_state()) == ("valid", None)
            assert recovered["state"] == "succeeded" and recovered["result"]["reason"] is None
            assert decision(await candidates(recovered_preview)) == [("aliyun", "manual", "accepted", None)]
            expected = [("aliyun", "manual", "rejected", "SHARE_EMPTY")]
            assert {
                "preview": decision(await candidates(preview)),
                "run": decision(run["result"]["search"]["candidates"]),
                "revalidation": (empty["state"], empty["result"]["validation_state"], empty["result"]["reason"]),
                "source": empty_state,
            } == {
                "preview": expected,
                "run": expected,
                "revalidation": ("succeeded", "valid", "SHARE_EMPTY"),
                "source": ("valid", "SHARE_EMPTY"),
            }

            for status, body, reason in (
                (200, {"items": [], "next_marker": "", "total_count": 1}, "SHARE_PAGINATION_INCOMPLETE"),
                (403, {"code": "Forbidden"}, "NATIVE_AUTH_REQUIRED"),
            ):
                listing[""] = status, body
                incomplete = await job("/search", f"preview-{reason}")
                assert incomplete["state"] == "partial_success" and incomplete["result"]["selection_status"] == "partial"
                assert incomplete["error"] == {"code": reason, "message": "1 个资源需要人工确认"}
                assert decision(await candidates(incomplete)) == [("aliyun", "manual", "review", reason)]
                rechecked = await job(revalidate, f"verify-{reason}")
                assert rechecked["state"] == "partial_success" and rechecked["error"]["code"] == reason
                assert (await source_state()) == ("transient", reason)

            assert all(call[0] in {"stat", "list", "free_space"} for call in drive.calls), drive.calls
