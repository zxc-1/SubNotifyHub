"""Run ordinary website and Telegram discovery through the native search API."""

import json
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from domain.media_workflows.search import SourceOutcome
from integrations.media_workflows.secret_vault import MediaSecretVault
from integrations.media_workflows.telegram_adapter import TelegramBotResult
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.search.results import source_outcome_view
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app
from tests.unit.media_workflows.test_telegram_sessions import FakeTelegram

_HASHES = {"dian115": "a" * 40, "re0": "b" * 40}
_BOTS = {"dian115": "PointTestBot", "re0": "HDHiveBot"}
_TERM = "Alternate title"


def test_public_search_entry_is_preserved_in_job_diagnostics():
    url = "https://re0.me/search?query=Film&type=multi&page=1"
    outcome = SourceOutcome("re0", "unsupported", (), 1, 0, False, "SEARCH_WEB_CHALLENGE", None, {}, user_entry_url=url)
    assert source_outcome_view(outcome)["user_entry_url"] == url


async def _login(telegram, key):
    status = await telegram.status()
    auth = await telegram.start_phone("admin:test", key + "-phone", status["session_revision"], "+10000000000")
    cid = auth["challenge_id"]
    pending = await telegram.confirm_code("admin:test", key + "-code", cid, auth["revision"], "12345")
    logged_in = await telegram.confirm_password("admin:test", key + "-password", cid, pending["revision"], "synthetic-password")
    assert logged_in["state"] == "succeeded"
    assert (await telegram.status())["state"] == "ready"


@asynccontextmanager
async def site_app(tmp_path, access, *, sources=("dian115", "re0")):
    path = tmp_path / "sites.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    searches = []

    class Catalog:
        async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
            return {"id": tmdb_id, "title": "Film", "release_date": "2024-01-01"}

    async def web(url, timeout):
        parsed = urlsplit(url)
        source, field = {"m.dian115.com": ("dian115", "q"), "re0.me": ("re0", "query")}[parsed.hostname]
        searches.append((source, parse_qs(parsed.query)[field][0]))
        html = f'<article><h2>Film.2024.2160p</h2><a href="magnet:?xt=urn:btih:{_HASHES[source]}">磁力链接</a></article>'
        return httpx.Response(200, text=html, headers={"content-type": "text/html"}, request=httpx.Request("GET", url))

    class Bot(FakeTelegram):
        async def search_bot(self, bot_username, term, limit):
            source = next(site for site, username in _BOTS.items() if username.casefold() == bot_username.lstrip("@").casefold())
            searches.append((source, term))
            return (TelegramBotResult("123", f"Film.2024.2160p\nmagnet:?xt=urn:btih:{_HASHES[source]}", ()),)

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
        runtime = app.state.media_workflows
        runtime.catalog._gateway = Catalog()
        runtime.search_sites.web_fetch = web
        settings = {"max_keywords": 1, "sources": [{"id": site, "enabled": True} for site in sources]}
        if access == "telegram_bot":
            runtime.telegram._adapter = Bot(runtime.jobs.clock)
            credential = await client.post(
                "/api/media/search/credentials/tg_private",
                headers={"Idempotency-Key": "cred"},
                json={"expected_revision": 1, "secret": {"api_hash": "example-hash"}},
            )
            assert credential.status_code == 200, credential.text
            settings.update(dian115={"access_mode": access, "bot_username": _BOTS["dian115"]}, re0={"access_mode": access}, tg_private={"api_id": 123})
        revision = (await runtime.config.get())["revision"]
        response = await client.patch(
            "/api/media/config", headers={"Idempotency-Key": "settings"}, json={"expected_revision": revision, "patch": {"search": settings}}
        )
        assert response.status_code == 200, response.text
        if access == "telegram_bot":
            await _login(runtime.telegram, "one")
        binding = (await runtime.library.confirm_binding(None, "isolated", "test:115")).binding_id
        created = await client.post(
            "/api/media/subscriptions",
            headers={"Idempotency-Key": "create"},
            json={
                "media_type": "movie",
                "tmdb_id": 42,
                "title": "Film",
                "target": {"binding_id": binding, "root_id": "0"},
                "policy": {"search_keywords": [_TERM]},
                "run_immediately": False,
            },
        )
        assert created.status_code == 201, created.text
        sub = created.json()["data"]["subscription"]["subscription_id"]
        yield runtime, client, sub, searches


async def _submit(client, sub):
    submitted = await client.post(f"/api/media/subscriptions/{sub}/search", headers={"Idempotency-Key": "search"}, json={"expected_revision": 1})
    assert submitted.status_code == 202, submitted.text
    return submitted.json()["data"]["job_id"]


async def _results(runtime, client, job):
    assert await runtime.run_once(runtime.jobs.clock())
    response = await client.get("/api/media/search-results/" + job)
    assert response.status_code == 200, response.text
    assert not await runtime.db.fetchall("SELECT 1 FROM mw_operation_receipts")
    return response.json()["data"]


@pytest.mark.asyncio
@pytest.mark.parametrize("access", ["web", "telegram_bot"])
async def test_both_sites_use_normal_user_search_without_site_api_credentials(tmp_path, access):
    async with site_app(tmp_path, access) as (runtime, client, sub, searches):
        sources = (await client.get("/api/media/search/sources")).json()["data"]["items"]
        for entry in (row for row in sources if row["id"] in _HASHES):
            assert entry.get("access_mode") == access, entry
            assert entry["available"] and not entry["unlock_ready"]
            assert entry["supports_keywords"] and not entry["supports_tmdb_id"]
            assert entry["supports_pagination"] is (entry["id"] == "dian115" and access == "web")
            assert entry["credentials_required"] is (access == "telegram_bot")
            assert "manage_credentials" not in entry["actions"]
            assert entry["user_entry_url"].startswith("https://")
        job = await _submit(client, sub)
        revision = (await runtime.config.get())["revision"]
        switched = await client.patch(
            "/api/media/config",
            headers={"Idempotency-Key": "switch"},
            json={"expected_revision": revision, "patch": {"search": {site: {"access_mode": "api"} for site in _HASHES}}},
        )
        assert switched.status_code == 200, switched.text
        result = await _results(runtime, client, job)
        assert searches == [(site, _TERM) for site in _HASHES], result
        assert result["counts"]["accepted"] == 2, result
        assert all(row["user_entry_url"].startswith("https://") for row in result["source_outcomes"])
        assert not any(value in str(result) for value in _HASHES.values())


@pytest.mark.asyncio
@pytest.mark.parametrize("access", ["web", "telegram_bot"])
@pytest.mark.parametrize("site", ["re0", "dian115"])
async def test_single_site_can_run_a_subscription_without_site_api_credentials(tmp_path, access, site):
    async with site_app(tmp_path, access, sources=(site,)) as (runtime, client, sub, searches):
        url = f"/api/media/subscriptions/{sub}"
        definition = (await client.get(url)).json()["data"]
        assert definition["effective_sources"] == [site] and not definition["excluded_sources"]
        started = await client.post(url + "/run", json={"expected_revision": definition["revision"]}, headers={"Idempotency-Key": "run"})
        assert started.status_code == 202, started.text
        job_id = started.json()["data"]["job_id"]
        row = await runtime.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (job_id,))
        frozen = json.loads(row["input_json"])
        assert frozen["effective_sources"] == [site] and frozen["re0_generation"] is None
        assert (frozen["telegram_generation"] is not None) == (access == "telegram_bot")
        await advance_job(runtime.runner, runtime.jobs, job_id, child_kind="acquisition.offline")
        assert searches == [(site, _TERM)]
        result = (await client.get(f"/api/media/search-results/{job_id}")).json()["data"]
        assert result["counts"]["accepted"] == 1


@pytest.mark.asyncio
async def test_challenge_keeps_the_frozen_ordinary_search_url(tmp_path):
    async with site_app(tmp_path, "web") as (runtime, client, sub, searches):

        async def challenge(url, timeout):
            searches.append(url)
            return httpx.Response(403, headers={"cf-mitigated": "challenge"})

        runtime.search_sites.web_fetch = challenge
        result = await _results(runtime, client, await _submit(client, sub))
        assert result["counts"]["hits"] == 0
        assert [row["user_entry_url"] for row in result["source_outcomes"]] == searches
        assert len(searches) == 2 and all("Alternate+title" in url for url in searches)
        assert all(row["error_code"] == "SEARCH_WEB_CHALLENGE" for row in result["source_outcomes"])


@pytest.mark.asyncio
@pytest.mark.parametrize(("identity", "code"), [("changed", "SESSION_IDENTITY_CHANGED"), ("legacy", "SEARCH_AUTH_REQUIRED")])
async def test_queued_bot_search_only_uses_its_frozen_session(tmp_path, identity, code):
    async with site_app(tmp_path, "telegram_bot") as (runtime, client, sub, searches):
        job = await _submit(client, sub)
        if identity == "changed":
            current = await runtime.telegram.status()
            await runtime.telegram.logout("admin:test", "out", current["session_revision"])
            await _login(runtime.telegram, "two")
        else:
            # Pre-generation persisted input may omit the field altogether.
            await runtime.db.execute("UPDATE mw_jobs SET input_json=json_remove(input_json,'$.telegram_generation') WHERE job_id=?", (job,))
        result = await _results(runtime, client, job)
        assert not searches and result["counts"]["hits"] == 0
        assert {row["source_id"]: row["error_code"] for row in result["source_outcomes"]} == dict.fromkeys(_HASHES, code)
        assert all(row["user_entry_url"] == "https://t.me/" + _BOTS[row["source_id"]] for row in result["source_outcomes"])


@pytest.mark.asyncio
async def test_web_preview_freezes_config_without_opening_unrelated_accounts(tmp_path, monkeypatch):
    async with site_app(tmp_path, "web") as (runtime, client, sub, _):

        async def unused(*args, **kwargs):
            pytest.fail("a public web preview must not load account material")

        for account in (runtime.telegram, runtime.re0_account):
            monkeypatch.setattr(account, "generation", unused)
            monkeypatch.setattr(account, "status_in", unused)
        job = await _submit(client, sub)
        row = await runtime.db.fetchone(
            "SELECT json_extract(input_json,'$.telegram_generation'),json_extract(input_json,'$.re0_generation') FROM mw_jobs WHERE job_id=?", (job,)
        )
        assert tuple(row) == (None, None)


@pytest.mark.asyncio
async def test_user_can_submit_the_chosen_link_after_a_website_requires_interaction(tmp_path):
    async with site_app(tmp_path, "web") as (runtime, client, sub, _):

        async def challenge(url, timeout):
            return httpx.Response(403, headers={"cf-mitigated": "challenge"})

        runtime.search_sites.web_fetch = challenge
        first = await _results(runtime, client, await _submit(client, sub))
        assert all(row["error_code"] == "SEARCH_WEB_CHALLENGE" and row["user_entry_url"] for row in first["source_outcomes"])
        sources = f"/api/media/subscriptions/{sub}/sources"

        async def add(revision, hash_digit):
            response = await client.post(
                sources,
                headers={"Idempotency-Key": "pick-" + hash_digit},
                json={"expected_revision": revision, "url": f"magnet:?xt=urn:btih:{hash_digit * 40}&dn=Film.2024.2160p"},
            )
            assert response.is_success, response.text
            return response.json()["data"]

        old = await add(1, "c")
        disabled = await client.patch(
            sources + "/" + old["source"]["source_id"],
            headers={"Idempotency-Key": "disable-old"},
            json={"expected_revision": old["revision"], "enabled": False},
        )
        assert disabled.is_success, disabled.text
        chosen = await add(disabled.json()["data"]["revision"], "d")
        switched = await client.patch(
            "/api/media/config",
            headers={"Idempotency-Key": "manual"},
            json={
                "expected_revision": (await runtime.config.get())["revision"],
                "patch": {"search": {"sources": [{"id": "manual", "enabled": True}], "validation": {"max_attempted": 1}}},
            },
        )
        assert switched.is_success, switched.text
        submitted = await client.post(
            f"/api/media/subscriptions/{sub}/search",
            headers={"Idempotency-Key": "search-selected"},
            json={"expected_revision": chosen["revision"]},
        )
        assert submitted.status_code == 202, submitted.text
        job = submitted.json()["data"]["job_id"]
        result = await _results(runtime, client, job)
        response = await client.get(f"/api/media/search-results/{job}/candidates")
        candidates = response.json()["data"]["items"]
        assert [row["provenance"][0]["message_id"] for row in candidates] == [chosen["source"]["source_id"]]
        assert result["search_status"] == "success" and result["counts"]["accepted"] == 1
        assert result["source_outcomes"][0]["requests"] == 1 and "magnet:?" not in response.text
