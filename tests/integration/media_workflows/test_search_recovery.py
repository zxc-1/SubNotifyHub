"""Exercise discovery recovery after an actual worker process exits between providers."""

import asyncio
import json
import multiprocessing
import os
from unittest import TestCase
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from integrations.media_workflows.credentials import credential_ref
from integrations.media_workflows.pansou import PansouSource
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app


def _fixture_sources(scratch, first, action, filtered):
    """Pansou and public Telegram fakes that record each request; the first run exits while Telegram's second page loads."""

    def record(source):
        with (scratch / "calls").open("a") as out:
            out.write(source + "\n")

    async def pansou(url, params, timeout):
        record("pansou")
        link = "magnet:?xt=urn:btih:" + "a" * 40 + "&tr=https://fixture.invalid/private-marker"
        hits = [{"note": "Other 2025" if action == "run" else "Fixture 2025", "url": link}] if first else []
        merged = {"magnet": hits}
        if first and filtered:
            merged["quark"] = [{"note": "Fixture 2025", "url": "https://pan.quark.cn/s/private-marker", "password": "pQ9z"}]
        return httpx.Response(200, json={"code": 0, "data": {"total": sum(map(len, merged.values())), "merged_by_type": merged}})

    async def telegram(url, **kwargs):
        before = parse_qs(urlsplit(url).query).get("before")
        record("tg.page2" if before else "tg.page1")
        if first and not before:
            title = "Other 2025" if action == "run" else "Fixture 2025"
            link = "magnet:?xt=urn:btih:" + "b" * 40 + "&tr=https://fixture.invalid/private-marker"
            return httpx.Response(
                200,
                text=(
                    '<div class="tgme_widget_message" data-post="fixture/42">'
                    f'<div class="tgme_widget_message_text">{title}<br><a href="{link}">磁力</a></div></div>'
                ),
            )
        if first and before:
            os._exit(74)
        return httpx.Response(200, text='<div class="tgme_channel_history"></div>')

    return record, pansou, telegram


async def _start_first_run(scratch, rt, client, action):
    async with rt.db.transaction() as tx:
        search = {
            "max_keywords": 1,
            "sources": [{"id": source, "enabled": True} for source in ("pansou", "tg_public")],
            "pansou": {"base_url": "https://fixture.invalid"},
            "tg": {"channels": [{"channel_id": "fixture"}]},
        }
        await rt.config.update_in(tx, 1, {"search": search}, "test")
    binding = (await rt.library.confirm_binding(None, "fixture", credential_ref("fixture-target"))).binding_id
    created = await client.post(
        "/api/media/subscriptions",
        headers={"Idempotency-Key": "create"},
        json={
            "media_type": "movie",
            "tmdb_id": 42,
            "title": "Fixture",
            "target": {"binding_id": binding, "root_id": "0"},
            "policy": {"generate_strm": False, "postprocess": {"notify": False, "emby_refresh": False}},
        },
    )
    assert created.status_code == 201, created.text
    sub = created.json()["data"]["subscription"]
    receipt = await client.post(
        f"/api/media/subscriptions/{sub['subscription_id']}/{action}",
        json={"expected_revision": sub["revision"]},
        headers={"Idempotency-Key": "once"},
    )
    assert receipt.status_code == 202
    (scratch / "id").write_text(receipt.json()["data"]["job_id"])
    runner = JobRunner(rt.jobs, rt.registry, worker_id="old", lease_ms=500, heartbeat_ms=50)
    await advance_job(runner, rt.jobs, receipt.json()["data"]["job_id"])
    pytest.fail("The second provider never ran")


async def _resume_after_loss(scratch, rt, client, stage, filtered):
    job_id = (scratch / "id").read_text()
    checkpoint = await rt.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='source.1'", (job_id,))
    original = json.loads(checkpoint[0]) if checkpoint else {}
    if original:
        assert original["outcome"]["hits_count"] == 1 + int(filtered)
    if stage == "legacy":
        # Counts were the only durable source evidence in the old checkpoint format.
        legacy = {key: original[key] for key in ("state", "processed", "total", "unit", "source_id", "source_rank", "enable_rapid", "outcome")}
        await rt.db.execute("UPDATE mw_job_steps SET checkpoint_json=? WHERE job_id=? AND step_key='source.1'", (json.dumps(legacy), job_id))
    if stage == "expired":
        from services.media_workflows.stores import events

        clock_ns = events.time_ns
        events.time_ns = lambda: clock_ns() + 125_000_000_000
    with TestCase().assertLogs("services.media_workflows.search.coordinator", level="INFO") as captured:
        await advance_job(rt.runner, rt.jobs, job_id)
    completed = [record for record in captured.records if record.getMessage() == "Media search source completed"]
    assert all(value not in repr([vars(record) for record in completed]) for value in ("magnet:?", "private-marker", "pQ9z", "secret_", "fixture.invalid"))
    summaries = {record.source_id: [getattr(record, "resource_kind_counts", None), getattr(record, "filter_reason_counts", None)] for record in completed}
    (scratch / "source-logs").write_text(json.dumps(summaries))
    root = "/api/media/search-results/" + job_id
    result = (await client.get(root)).json()["data"]
    candidates = (await client.get(root + "/candidates")).json()["data"]["items"]
    detail = (await client.get("/api/media/jobs/" + job_id)).text
    checkpoints = await rt.db.fetchall("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=?", (job_id,))
    assert all("private-marker" not in text and "magnet:?" not in text for text in [detail, json.dumps(candidates), *[row[0] for row in checkpoints]])
    (scratch / "result").write_text(json.dumps([result, candidates]))


def _worker(scratch, stage, action, filtered):
    from integrations.media_workflows import search_sources

    async def run():
        first = stage == "first"
        path = scratch / "media.db"
        record, pansou, telegram = _fixture_sources(scratch, first, action, filtered)
        PansouSource._get = staticmethod(pansou)
        search_sources.telegram_http_get = telegram
        if first:
            await apply_migrations(path)
            MediaSecretVault.initialize(path)
        app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.test") as client:
            rt = app.state.media_workflows

            async def details(kind, tmdb_id):
                record("catalog")
                return {"id": tmdb_id, "title": "Fixture", "release_date": "2025-01-01"}

            rt.catalog.details = details
            if first:
                await _start_first_run(scratch, rt, client, action)
            await _resume_after_loss(scratch, rt, client, stage, filtered)

    asyncio.run(run())


@pytest.mark.parametrize(("action", "stage"), [("search", "reopen"), ("search", "legacy"), ("run", "reopen"), ("search", "expired")])
def test_search_recovers_confirmed_source_before_second_provider_after_process_loss(tmp_path, action, stage):
    context = multiprocessing.get_context("spawn")
    filtered = (action, stage) == ("search", "reopen")
    for step, status in (("first", 74), (stage, 0)):
        process = context.Process(target=_worker, args=(tmp_path, step, action, filtered))
        process.start()
        process.join(30)
        if process.is_alive():
            process.kill()
            process.join(5)
        assert process.exitcode == status
    result, rows = json.loads((tmp_path / "result").read_text())
    calls = (tmp_path / "calls").read_text().splitlines()
    assert calls.count("pansou") == 1 and calls.count("catalog") == 1
    assert calls.count("tg.page1") == 1 and calls.count("tg.page2") == (1 if stage == "expired" else 2)
    assert result["source_outcomes"][1]["hits_count"] == 1
    assert result["source_outcomes"][1]["requests"] == (2 if stage == "expired" else 3)
    summaries = json.loads((tmp_path / "source-logs").read_text())
    expected_kinds = {} if stage == "legacy" else {"magnet": 1}
    if filtered:
        expected_kinds["share"] = 1
    media_rejection = {"MEDIA_TITLE_MISMATCH": 1} if action == "run" else {}
    pansou_rejections = {"RAPID_DISABLED_BY_POLICY": 1} if filtered else media_rejection
    assert summaries == {"pansou": [expected_kinds, pansou_rejections], "tg_public": [{"magnet": 1}, media_rejection]}
    if stage != "legacy":
        assert result["source_outcomes"][0]["hits_count"] == 1 + int(filtered) and result["counts"]["hits"] == 2
        assert sorted((row["resource_kind"], row["source_hint"], row["secret_configured"]) for row in rows) == [
            ("magnet", "pansou", True),
            ("magnet", "tg_public", True),
        ] + ([("share", "pansou", True)] if filtered else [])
        if stage == "expired":
            assert result["job_state"] == "partial_success" and result["source_outcomes"][1]["error_code"] == "SEARCH_BUDGET_EXCEEDED"
    else:
        assert result["job_state"] == "partial_success" and result["truncated"]
        assert result["source_outcomes"][0]["error_code"] == "SEARCH_CHECKPOINT_INCOMPLETE" and [row["source_hint"] for row in rows] == ["tg_public"]


@pytest.mark.asyncio
async def test_private_checkpoints_preserve_provider_evidence_and_enforce_byte_and_identity_limits(tmp_path):
    from dataclasses import asdict, replace

    from domain.media_workflows.jobs import CommandContext, JobCommand
    from domain.media_workflows.search import ResourceProvenance, SearchQuery, SourceOutcome
    from services.media_workflows.config import MediaConfig
    from services.media_workflows.jobs.registry import JobExecution
    from services.media_workflows.search.checkpoints import SearchCheckpoints
    from services.media_workflows.search.normalizer import ResourceNormalizer

    path = tmp_path / "evidence.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    async with app.router.lifespan_context(app):
        rt = app.state.media_workflows
        actor = CommandContext("admin:fixture", "admin_api", "request", "trace", "fixture")
        await rt.jobs.create(JobCommand("subscription.search", "fixture", "test", {}, 1, "library:default", actor))
        claim = await rt.jobs.claim("fixture", rt.jobs.clock(), 60_000)
        execution = JobExecution(claim, await rt.jobs.execution_details(claim), rt.jobs, actor, "span")
        normalizer = ResourceNormalizer(rt.secrets, owner_ref="library:default")
        query = SearchQuery("movie", 42, "Fixture", None, 2025, (), (), (), (), (), ("magnet",), False)
        source = ResourceProvenance("manual", None, None, None, 1, None)
        hits = [await normalizer.normalize("magnet:?xt=urn:btih:" + letter * 40, "Fixture 2025", None, query, source) for letter in "ab"]
        outcome = SourceOutcome("manual", "success", tuple(hits), 2, 0, False, None, None, {})
        config = MediaConfig.model_validate({"search": {"max_hits": 1}})
        evidence = SearchCheckpoints(execution, rt.db, rt.secrets, config)
        # The aggregate display limit does not discard hits that the provider returned for downstream selection.
        assert await evidence.finish(1, outcome, False) == outcome

        clipped = replace(outcome, hits=(hits[0],), status="partial", truncated=True, error_code="SEARCH_HIT_BUDGET_EXCEEDED")
        cap = len(json.dumps(asdict(clipped), ensure_ascii=False, separators=(",", ":")).encode())
        bounded = MediaConfig.model_validate({"search": {"max_result_bytes": cap}})
        assert await SearchCheckpoints(execution, rt.db, rt.secrets, bounded).finish(2, outcome, False) == clipped
        resumed = SearchCheckpoints(replace(execution, job=await rt.jobs.execution_details(claim)), rt.db, rt.secrets, config)
        assert await resumed.restore(1, "manual") == outcome and await resumed.restore(2, "manual") == clipped

        protected = replace(outcome, source_id="tg_private")
        stale = {"telegram_generation": (await rt.telegram.generation()) + 1}
        checked = await rt.search._check_restored_identity(protected, config.search, stale)
        assert (checked.status, checked.error_code, checked.hits) == ("failed", "SESSION_IDENTITY_CHANGED", ())
