import json

import pytest

from domain.media_workflows.library import CloudEntry
from tests.integration.media_workflows.test_public_site_sources import site_app
from tests.media_workflows_support import build_test_app


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["library.scan", "library.analyze"])
async def test_library_dependencies_and_catalog_alias_survive_database_reopen(tmp_path, stage):
    async with site_app(tmp_path, "web", sources=("dian115",)) as (runtime, client, sub, _):

        class Catalog:
            async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
                return {
                    "id": tmdb_id,
                    "title": "Film",
                    "release_date": "2024-01-01",
                    "alternative_titles": {"titles": [{"title": "Alternate Film"}]},
                }

        runtime.catalog._gateway = Catalog()
        drive = runtime.drive
        subscription = (await client.get(f"/api/media/subscriptions/{sub}")).json()["data"]
        drive.add(CloudEntry(subscription["target"]["binding_id"], "existing", "0", "Alternate Film.2024.1080p.mkv", False, 100, "a" * 40, None, 1))
        response = await client.post(f"/api/media/subscriptions/{sub}/run", headers={"Idempotency-Key": "reopen"}, json={"expected_revision": 1})
        assert response.status_code == 202, response.text
        parent_id = response.json()["data"]["job_id"]
        now = [runtime.jobs.clock()]
        runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
        for _ in range(30):
            worked = await runtime.run_once(now[0])
            dependency = await runtime.db.fetchone("SELECT job_id FROM mw_jobs WHERE parent_job_id=? AND kind=?", (parent_id, stage))
            if dependency:
                break
            if not worked:
                now[0] += 5000
        assert dependency
        frozen_id = dependency[0]
        metadata = await runtime.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='metadata'", (parent_id,))
        assert "Alternate Film" in json.loads(metadata[0])["aliases"]

    app = build_test_app(tmp_path / "sites.db", enabled=True, drive_factory=lambda _: drive)
    async with app.router.lifespan_context(app):
        runtime = app.state.media_workflows
        runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
        for _ in range(50):
            worked = await runtime.run_once(now[0])
            parent = await runtime.jobs.get(parent_id)
            if parent["state"] in {"succeeded", "failed", "waiting_review"}:
                break
            if not worked:
                now[0] += 5000
        assert parent["state"] == "succeeded", parent
        assert parent["result"]["counts"]["verified"] == 1
        children = await runtime.db.fetchall("SELECT job_id,kind FROM mw_jobs WHERE parent_job_id=?", (parent_id,))
        assert len(children) == 2
        assert [row["job_id"] for row in children if row["kind"] == stage] == [frozen_id]
        assert not await runtime.db.fetchone("SELECT 1 FROM mw_operation_receipts")
        assert not [call for call in drive.calls if call[0] in {"mkdir", "copy", "move", "rename"}]


@pytest.mark.asyncio
async def test_automatic_organization_resumes_frozen_plan_after_database_reopen(tmp_path):
    from domain.media_workflows.acquisition import ExpandedShare, SourceCandidate
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.migrations import apply_migrations
    from services.media_workflows.search.normalizer import build_media_evidence
    from tests.integration.media_workflows.test_subscription_api import operator
    from tests.media_workflows_fake_drive import FakeDrive
    from tests.media_workflows_support import advance_job

    class Drive(FakeDrive):
        receives = 0

        async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
            self.receives += 1
            self.add(CloudEntry(binding_id, "received", parent_id, "Film.2024.1080p.mkv", False, 100, "a" * 40, None, 1))

    class Catalog:
        async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
            return {"id": tmdb_id, "title": "Film", "release_date": "2024-01-01"}

    async def expand(hit, deadline, max_candidates, *, query):
        name = "Film.2024.1080p.mkv"
        return ExpandedShare(
            (
                SourceCandidate(
                    "source",
                    "pan115",
                    {"file_id": "source", "name": name},
                    hit.secret_ref,
                    build_media_evidence(name, query, None, None),
                    100,
                    "a" * 40,
                    hit.provenance,
                ),
            ),
            True,
            None,
            None,
        )

    path = tmp_path / "organize.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = Drive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    async with app.router.lifespan_context(app):
        runtime = app.state.media_workflows
        runtime.catalog._gateway = Catalog()
        runtime.search.expand_share = expand
        binding = (await runtime.library.confirm_binding(None, "isolated", "test:115")).binding_id
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(tx, 1, {"search": {"sources": [{"id": "manual", "enabled": True}]}}, "test")
        commands, actor = runtime.subscription_commands, operator()
        item = (
            await commands.create(
                actor,
                {
                    "media_type": "movie",
                    "tmdb_id": 42,
                    "title": "Film",
                    "lifecycle": "paused",
                    "target": {"binding_id": binding, "root_id": "0"},
                    "policy": {"organize": True, "search_sources": ["manual"]},
                },
                "create",
            )
        )["subscription"]
        sub_id = item["subscription_id"]
        added = await commands.add_source(actor, sub_id, item["revision"], "https://115.com/s/synthetic", None, "source")
        active = await commands.resume(actor, sub_id, added["revision"], "activate")
        receipt = await commands.run(actor, sub_id, active["revision"], "run")
        now = [runtime.jobs.clock()]
        execute = await advance_job(runtime.runner, runtime.jobs, receipt.job_id, now=now, child_kind="plan.execute")
        assert execute["state"] == "queued" and drive.receives == 1

    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    async with app.router.lifespan_context(app):
        runtime = app.state.media_workflows
        final = await advance_job(runtime.runner, runtime.jobs, receipt.job_id, now=now)
        assert final["state"] == "succeeded", final
        assert (await runtime.jobs.get(execute["job_id"]))["state"] == "succeeded"
        assert (await runtime.db.fetchone("SELECT count(*) FROM mw_jobs WHERE kind='plan.build'"))[0] == 1
        assert (await runtime.db.fetchone("SELECT count(*) FROM mw_jobs WHERE kind='plan.execute'"))[0] == 1
        plan_id = (await runtime.db.fetchone("SELECT plan_id FROM mw_plans WHERE kind='organize'"))[0]
        assert (await runtime.plans.get(plan_id))["state"] == "complete"
        assert drive.receives == 1 and len([call for call in drive.calls if call[0] == "rename"]) == 1
