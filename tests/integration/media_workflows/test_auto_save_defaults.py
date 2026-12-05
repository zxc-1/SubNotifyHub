import pytest

from domain.media_workflows.library import CloudEntry
from services.media_workflows.stores.strm import StrmProfile
from tests.integration.media_workflows.test_automations import advance, automation_fixture, request, run

__all__ = ["automation_fixture"]
pytestmark = pytest.mark.asyncio


async def test_new_auto_save_freezes_defaults_and_preserves_explicit_unrestricted_extensions(automation_fixture):
    reopen, _, _, _ = automation_fixture
    async with reopen() as (client, runtime, binding):
        base = {"name": "Daily", "kind": "auto_save", "url": "https://115.com/s/fixture", "password": "pw", "target": {"binding_id": binding, "root_id": "0"}}
        inherited = await request(client, "POST", "", base, "before", 201)
        initial = inherited["definition"]
        assert initial["cron"] == "0 19-23 * * *"
        assert set(initial["file_filter"]["extensions"]) == {".mp4", ".mkv", ".avi", ".rmvb", ".flv", ".wmv", ".mov", ".m4v"}
        assert initial["generate_strm"] and initial["ignore_extension"]
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(tx, 1, {"auto_save_defaults": {"cron": "0 5 * * *", "extensions": [".mp4"], "generate_strm": False}}, "tester")
        later = await request(client, "POST", "", base, "after", 201)
        assert later["definition"]["cron"] == "0 5 * * *" and later["definition"]["file_filter"]["extensions"] == [".mp4"]
        assert not later["definition"]["generate_strm"]
        assert (await client.get("/api/media/automation-tasks/" + inherited["task_id"])).json()["data"]["definition"] == initial
        explicit = await request(client, "POST", "", {**base, "file_filter": {"extensions": None}, "ignore_extension": False}, "explicit", 201)
        assert explicit["definition"]["file_filter"]["extensions"] is None and not explicit["definition"]["ignore_extension"]


@pytest.mark.parametrize("generate", [True, False])
async def test_auto_save_filters_existing_sibling_and_generates_strm_only_for_new_receipts(automation_fixture, tmp_path, generate):
    reopen, drive, share, now = automation_fixture
    share["11"] += [{"id": "102", "name": "Already.mkv", "is_dir": False, "size": 3}, {"id": "103", "name": "Readme.txt", "is_dir": False, "size": 3}]
    drive.source = {item["id"]: item for item in share["11"]}
    async with reopen() as (client, runtime, binding):
        drive.add(CloudEntry(binding, "target", "0", "Target", True, 0, None, None, None))
        drive.add(CloudEntry(binding, "existing", "target", "Already.mp4", False, 3, None, None, None))
        await runtime.strm_store.create(
            StrmProfile(name="Receiving", binding_id=binding, cloud_root_id="target", output_root=str(tmp_path / "output"), base_url="https://example.test")
        )
        body = {
            "name": "Daily",
            "kind": "auto_save",
            "url": "https://115.com/s/fixture",
            "password": "secret-fixture",
            "source_root_id": "11",
            "target": {"binding_id": binding, "root_id": "target"},
            "generate_strm": generate,
        }
        task = await request(client, "POST", "", body, "create", 201)
        completed = await advance(runtime, now, await run(client, task, "run"))
        assert completed["state"] == "succeeded", completed
        assert drive.received == ["101"]
        paths = [p.name for p in (tmp_path / "output").rglob("*.strm")]
        assert paths == (["Film.strm"] if generate else [])
        assert (await advance(runtime, now, await run(client, task, "repeat")))["state"] == "succeeded"
        assert drive.received == ["101"]


async def test_saved_files_remain_successfully_recorded_if_organized_strm_needs_review(automation_fixture, tmp_path):
    reopen, drive, share, now = automation_fixture
    drive.source = {item["id"]: item for item in share["11"]}
    async with reopen() as (client, runtime, binding):
        drive.add(CloudEntry(binding, "target", "0", "Target", True, 0, None, None, None))
        await runtime.strm_store.create(
            StrmProfile(
                name="Review",
                binding_id=binding,
                cloud_root_id="target",
                output_root=str(tmp_path / "review"),
                mode="organized",
                base_url="https://example.test",
            )
        )
        task = await request(
            client,
            "POST",
            "",
            {
                "name": "With review",
                "kind": "auto_save",
                "url": "https://115.com/s/fixture",
                "password": "secret-fixture",
                "source_root_id": "11",
                "target": {"binding_id": binding, "root_id": "target"},
            },
            "new",
            201,
        )
        job = await run(client, task, "run")
        last = None
        for _ in range(80):
            last = await runtime.jobs.get(job)
            if last["state"] == "partial_success":
                break
            if not await runtime.run_once(now[0]):
                now[0] += 1000
        assert last["state"] == "partial_success", last
        assert last["result"]["counts"]["saved_files"] == 1 and len(drive.received) == 1


async def test_preexisting_auto_save_idempotency_receipt_replays_after_upgrade(automation_fixture):
    from services.media_workflows.automation_models import AutoSaveCreate

    reopen, _, _, _ = automation_fixture
    async with reopen() as (client, runtime, binding):
        body = {
            "kind": "auto_save",
            "name": "Daily",
            "url": "https://115.com/s/fixture",
            "password": "secret",
            "target": {"binding_id": binding, "root_id": "0"},
        }
        first = await request(client, "POST", "", body, "original", 201)
        old = AutoSaveCreate.model_validate(body).model_dump(mode="json", exclude={"url", "password", "generate_strm", "ignore_extension"})
        old["credential"] = {"share_code": "fixture", "receive_code": "secret"}
        old_digest = runtime.requests._digest(old)
        await runtime.db.execute("UPDATE mw_idempotency SET request_digest=? WHERE operation='automation.create' AND request_key='original'", (old_digest,))
        assert (await request(client, "POST", "", body, "original", 201))["task_id"] == first["task_id"]
