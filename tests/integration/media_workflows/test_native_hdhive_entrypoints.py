from types import SimpleNamespace

import httpx
import pytest

from application.usecases.subscription_entrypoints import library_actor
from domain.media_workflows.errors import MediaWorkflowError
from integrations.hdhive.openapi import HDHiveApplication, HDHiveOpenAPI
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.search.resource_access import ResourceAccessService
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.secrets import SecretsStore


@pytest.mark.asyncio
async def test_native_hdhive_quote_expires_and_deduplicates_old_and_new_host_after_lost_reply(tmp_path):
    from application.usecases.media_workflows.manual_resource import ManualResourceCommands
    from domain.media_workflows.models import CommandContext, JobCommand, SearchQuery
    from integrations.hdhive.urls import parse_hdhive_url
    from integrations.media_workflows.re0_search import Re0Source
    from services.media_workflows.config import SearchConfig, UnlockBudget
    from services.media_workflows.search.normalizer import ResourceNormalizer
    from services.media_workflows.stores.events import wall_time_ms

    price = 5
    released = False
    post_calls = 0

    async def provider(method, url, *, headers, json=None):
        nonlocal post_calls, released
        assert url.startswith("https://hdhive.com/api/open/")
        assert headers["Authorization"] == "Bearer fixture-access"
        if method == "POST":
            assert json == {"slug": "resource1"}
            post_calls += 1
            released = True
            raise httpx.ReadTimeout("simulated lost response")
        if "/resources/movie/6" in url:
            item = {"slug": "resource1", "title": "Movie", "pan_type": "115", "is_unlocked": released, "unlock_points": price}
            return httpx.Response(200, json={"success": True, "data": [item], "meta": {"total": 1}})
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "slug": "resource1",
                    "title": "Movie",
                    "pan_type": "115",
                    "is_unlocked": released,
                    "unlock_points": price,
                    **({"url": "https://115.com/s/manualresult"} if released else {}),
                },
            },
        )

    class Account:
        api = HDHiveOpenAPI(verified_base_urls=("https://hdhive.com",), request=provider)

        async def generation(self):
            return 1

        async def credentials(self, *, config, generation):
            assert generation == 1
            return SimpleNamespace(
                app=HDHiveApplication("https://hdhive.com", "client", "fixture-secret", "https://example.test/reply"),
                access_token="fixture-access",
                account_key="same-authorized-account",
                scopes=("read", "unlock"),
                generation=1,
            )

    path = tmp_path / "manual.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    now = 1000
    actor = library_actor("tg", "7")
    stranger = library_actor("tg", "8")
    try:
        jobs, secrets = JobStore(db, clock=lambda: now), SecretsStore(db, vault)
        access = ResourceAccessService(jobs, ReceiptStore(db, jobs), secrets)
        commands = ManualResourceCommands(
            jobs,
            IdempotencyStore(db, vault),
            secrets,
            access,
            Account(),
            ConfigStore(db),
            parse_link=parse_hdhive_url,
            source_factory=Re0Source,
            quote_ttl_ms=500,
        )
        old, new = "https://hdhive.com/resource/resource1", "https://re0.me/resource/resource1"
        expired = (await commands.preview(actor, chat_id=7, url=old))["items"][0]
        assert expired["cost"] == 5 and post_calls == 0
        with pytest.raises(MediaWorkflowError) as bad_scope:
            await commands.confirm(stranger, chat_id=8, quote_ref=expired["quote_ref"])
        assert bad_scope.value.code == "HDHIVE_QUOTE_UNAVAILABLE"
        now += 500
        with pytest.raises(MediaWorkflowError) as stale:
            await commands.confirm(actor, chat_id=7, quote_ref=expired["quote_ref"])
        assert stale.value.code == "HDHIVE_QUOTE_UNAVAILABLE"

        with pytest.raises(MediaWorkflowError) as unknown_id:
            await commands.preview(actor, chat_id=7, url="https://re0.me/movie/6")
        assert unknown_id.value.code == "HDHIVE_MEDIA_ID_REQUIRED"
        registry = JobRegistry()
        registry.register("resource.unlock", commands.handle, control=commands.control)
        runner = JobRunner(jobs, registry, worker_id="manual", lease_ms=5_000, heartbeat_ms=100)
        quote = (await commands.preview(actor, chat_id=7, url=old))["items"][0]
        high = await commands.confirm(actor, chat_id=7, quote_ref=quote["quote_ref"])
        price = 8
        assert await runner.run_once()
        assert (await jobs.get(high["job_id"]))["error"]["code"] == "UNLOCK_PRICE_CHANGED"
        assert post_calls == 0
        price = 5
        re0 = Re0Source(SearchConfig(), Account(), ResourceNormalizer(secrets, owner_ref="library:default", clock=lambda: now), generation=1)
        query = SearchQuery("movie", 6, "Movie", None, None, (), (), (), (), ("pan115",), ("share",), False)
        automatic_hit = (await re0.discover(query, (), wall_time_ms() + 10_000)).hits[0]
        first = (await commands.preview(actor, chat_id=7, url=old))["items"][0]
        second = (await commands.preview(actor, chat_id=7, url=new))["items"][0]
        initial = await commands.confirm(actor, chat_id=7, quote_ref=first["quote_ref"])
        assert await commands.confirm(actor, chat_id=7, quote_ref=first["quote_ref"]) == initial
        assert await runner.run_once()
        assert await runner.run_once()
        assert await runner.run_once()
        assert (await jobs.get(initial["job_id"]))["state"] == "succeeded"
        accepted = await commands.confirm(actor, chat_id=7, quote_ref=second["quote_ref"])
        assert await runner.run_once()
        result = await commands.result(actor, chat_id=7, job_id=accepted["job_id"])
        assert result["state"] == "succeeded" and result["url"] == "https://115.com/s/manualresult"
        assert post_calls == 1
        await jobs.create(
            JobCommand(
                "subscription.run",
                "sub",
                "sub",
                {},
                1,
                "library:default",
                CommandContext("system:fixture", "scheduler", "req", "trace", "native:fixture"),
            )
        )
        claim = await jobs.claim("automatic", now, 5_000)
        reused = await access.resolve(
            claim,
            automatic_hit,
            adapter=re0,
            budget=UnlockBudget(),
            owner_ref="library:default",
            enable_rapid=False,
            allowed_providers={"pan115"},
        )
        assert reused.access_state == "ready" and post_calls == 1
        with pytest.raises(MediaWorkflowError):
            await commands.result(actor, chat_id=8, job_id=accepted["job_id"])
        rows = await db.fetchall("SELECT input_json,result_json FROM mw_jobs WHERE kind='resource.unlock'")
        assert all("manualresult" not in row["input_json"] and "manualresult" not in (row["result_json"] or "") for row in rows)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_native_hdhive_telegram_card_uses_managed_commands_and_keeps_group_secret_private(monkeypatch):
    from tg_bot.features.hdhive import callbacks, handlers

    answers, edits, sent, calls = [], [], [], []

    class Manual:
        async def preview(self, actor, *, chat_id, url):
            calls.append(("preview", actor.key, chat_id, url))
            return {"items": [{"quote_ref": "fixturequote", "title": "Example", "cost": 5, "access_state": "locked"}]}

        async def confirm(self, actor, *, chat_id, quote_ref):
            calls.append(("confirm", actor.key, chat_id, quote_ref))
            if actor.key != "tg:7":
                raise MediaWorkflowError("HDHIVE_QUOTE_UNAVAILABLE", "wrong actor")
            return {"job_id": "fixturejob", "state": "queued"}

        async def result(self, actor, *, chat_id, job_id):
            calls.append(("result", actor.key, chat_id, job_id))
            return {"state": "succeeded", "url": "https://115.com/s/fixture", "password": "secretpass"}

    async def edit(chat_id, message_id, text, reply_markup=None):
        edits.append((chat_id, message_id, text, reply_markup))

    async def respond(*args):
        answers.append(args)

    async def message(chat_id, text, reply_markup=None):
        sent.append((chat_id, text))

    monkeypatch.setattr(handlers, "native_selected", lambda: True)
    monkeypatch.setattr(callbacks, "native_selected", lambda: True)
    monkeypatch.setattr(handlers, "get_native_subscription_backend", lambda: SimpleNamespace(manual_resources=Manual()))
    monkeypatch.setattr(handlers, "tg_edit_message_kb", edit)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", edit)
    monkeypatch.setattr(callbacks, "tg_answer_callback", respond)
    monkeypatch.setattr(handlers, "tg_send_message", message)
    assert (
        await handlers.handle_hdhive_link_result(
            chat_id=-11,
            user_id=7,
            chat_type="group",
            url="https://re0.me/resource/a",
            edit_message_id=55,
        )
        == handlers.HDHiveHandleStatus.ACTION_REQUIRED
    )
    confirm = edits[-1][3]["inline_keyboard"][0][0]["callback_data"]

    async def click(data, user=7):
        await callbacks.process_hdhive_callback(
            {
                "data": data,
                "id": str(user),
                "from": {"id": user},
                "message": {"chat": {"id": -11, "type": "group"}, "message_id": 55},
            }
        )

    await click(confirm, user=8)
    assert answers[-1][-1] is True
    await click(confirm)
    status = edits[-1][3]["inline_keyboard"][0][0]["callback_data"]
    await click(status)
    assert sent == [(7, "https://115.com/s/fixture\n提取码：secretpass")]
    assert all("secretpass" not in row[2] for row in edits)
    assert [item[:3] for item in calls] == [("preview", "tg:7", -11), ("confirm", "tg:8", -11), ("confirm", "tg:7", -11), ("result", "tg:7", -11)]
