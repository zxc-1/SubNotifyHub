"""Absolute cloud classifications resolve from the selected account's root."""

import pytest

from services.media_workflows.stores.config import ConfigStore
from tests.integration.media_workflows.test_directory_analysis_surface import directory
from tests.integration.media_workflows.test_organization_recovery import _CONTEXT, _components, _preview, _setup
from tests.media_workflows_fake_drive import FakeDrive

__all__ = ["directory"]

pytestmark = pytest.mark.asyncio


async def test_legacy_absolute_directory_import_and_http_preview(media_client):
    response = await media_client.post(
        "/api/media/organization/import",
        json={
            "expected_revision": 1,
            "document": {"version": "1.0", "tmdbDirectoryConfig": {"Movies": {"media_types": ["movie"], "path": "/Movies", "priority": 1}}},
        },
        headers={"Idempotency-Key": "absolute"},
    )
    assert response.status_code == 200, response.text
    preview = await media_client.post(
        "/api/media/organization/preview", json={"media_type": "movie", "tmdb_id": 7, "filename": "Original.mkv", "canonical": {"title": "Film", "year": 2024}}
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["data"]["cloud_absolute"] is True
    assert preview.json()["data"]["relative_path"].startswith("Movies/Film")
    exported = await media_client.get("/api/media/organization/export", params={"format": "mediahelp"})
    assert exported.json()["data"]["document"]["tmdbDirectoryConfig"]["Movies"]["path"] == "/Movies"


@pytest.mark.parametrize("mode", ["copy", "move"])
async def test_absolute_rule_executes_from_cloud_root_and_freezes_root(mode, tmp_path):
    path = tmp_path / "absolute.db"
    drive = FakeDrive()
    await _setup(path, drive)
    db, jobs, analyses, plans, runner, commands, confirmer = await _components(path, drive)
    try:
        config = ConfigStore(db)
        async with db.transaction() as tx:
            await config.update_in(
                tx,
                1,
                {"organization": {"rules": [{"rule_id": "abs", "media_type": "movie", "category_template": "/Movies", "title_template": "{title}"}]}},
                "admin:test",
            )
        plan_id = await _preview(jobs, runner, commands, mode)
        plan = await plans.get(plan_id)
        assert not plan["conflicts"]
        actions = (await plans.actions(plan_id))["items"]
        assert {action["after"]["target_root_id"] for action in actions} == {"0"}
        assert any(action["kind"] == "mkdir" and action["after"]["parent_id"] == "0" and action["after"]["name"] == "Movies" for action in actions)
        _, receipt = await confirmer.execute(_CONTEXT, "execute", plan_id, expected_revision=plan["revision"], digest=plan["digest"])
        assert await runner.run_once()
        result = await jobs.get(receipt["job_id"])
        assert result["state"] == "succeeded", result
        match = (await analyses.freeze_selection("analysis", 1, {"match_ids": ["match"]}))[0]
        target = match["organization_target"]
        parent = await drive.stat("binding", target["parent_id"])
        category = await drive.stat("binding", parent.parent_id)
        assert category.name == "Movies" and category.parent_id == "0"
        assert drive.entries["binding", "movie"].parent_id == ("source" if mode == "copy" else target["parent_id"])
    finally:
        await db.close()


async def test_absolute_share_plan_uses_root_account_and_frozen_destinations(directory, monkeypatch):
    from domain.media_workflows.library import CloudEntry
    from tests.integration.media_workflows.test_directory_analysis_surface import created, wait_for_result
    from tests.integration.media_workflows.test_share_analysis_surface import share

    async with directory() as (client, runtime, binding):
        config = await runtime.config.get()
        changed = await client.patch(
            "/api/media/config",
            json={
                "expected_revision": config["revision"],
                "patch": {"organization": {"rules": [{"rule_id": "abs", "media_type": "movie", "category_template": "/Movies", "title_template": "{title}"}]}},
            },
            headers={"Idempotency-Key": "rules"},
        )
        assert changed.status_code == 200, changed.text
        url = await share(client, runtime, binding)
        current = (await client.get(url)).json()["data"]
        leaf = (await client.get(url + "/files", params={"decision": "auto"})).json()["data"]["items"][0]
        job = await created(
            client,
            url + "/receive-plans",
            "receive",
            {"expected_revision": current["revision"], "binding_id": binding, "target_root_id": "9", "selection": {"entry_keys": [leaf["entry_key"]]}},
        )
        plan_id = (await wait_for_result(client, runtime, job))["plan_id"]
        plan = await runtime.plans.get(plan_id)
        assert plan["inputs"]["entries"][0]["target_root_id"] == "0"
        assert (await runtime.plans.actions(plan_id))["items"][0]["after"]["target_root_id"] == "0"

        async def receive(binding_id, code, password, file_id, parent):
            runtime.drive.add(CloudEntry(binding_id, "received", parent, leaf["name"], False, leaf["size"], None, None, None))

        monkeypatch.setattr(runtime.drive, "receive_share_file", receive, raising=False)
        execute = await created(client, f"/api/media/plans/{plan_id}/execute", "execute", {"expected_revision": plan["revision"], "digest": plan["digest"]})
        result = await wait_for_result(client, runtime, execute)
        target = await runtime.drive.stat(binding, result["targets"][0]["file_id"])
        title = await runtime.drive.stat(binding, target.parent_id)
        category = await runtime.drive.stat(binding, title.parent_id)
        assert (category.name, category.parent_id) == ("Movies", "0")


async def test_absolute_rule_bot_destination_preserves_root_semantics():
    from application.usecases.media_workflows.bot_organization import BotOrganization
    from services.media_workflows.config import OrganizationConfig

    config = OrganizationConfig.model_validate(
        {"rules": [{"rule_id": "abs", "media_type": "movie", "category_template": "/Movies", "title_template": "{title}"}]}
    )
    # Share manifest leaves always carry their entry key and source path.
    leaf = {
        "entry_key": "film",
        "relative_path": "Film.mkv",
        "tmdb_id": 7,
        "media_type": "movie",
        "decision": "auto",
        "name": "Film.mkv",
        "size": 1,
        "episodes": [],
        "canonical": {"title": "Film", "year": 2024},
    }
    (target,) = BotOrganization._destinations([leaf], config, "target")
    assert target["target_root_id"] == "0" and target["target_relative_path"].startswith("Movies/")


def test_share_subtitle_targets_use_video_template_and_keep_languages():
    from services.media_workflows.config import OrganizationConfig
    from services.media_workflows.library.share_naming import share_targets

    config = OrganizationConfig.model_validate(
        {
            "rules": [
                {
                    "rule_id": "abs",
                    "media_type": "movie",
                    "category_template": "/Movies",
                    "title_template": "{title}",
                    "file_template": "{title}.{resolution}{extension}",
                }
            ]
        }
    )
    common = {"tmdb_id": 7, "media_type": "movie", "decision": "auto", "size": 1, "episodes": [], "canonical": {"title": "Film", "year": 2024}}
    video = {**common, "kind": "video", "entry_key": "v", "name": "Film.mkv", "relative_path": "Film.mkv", "quality": {"resolution": "2160p"}}
    captions = [
        {**common, "kind": "subtitle", "entry_key": lang, "companion_entry_key": "v", "name": f"Film.{lang}.srt", "relative_path": f"Film.{lang}.srt"}
        for lang in ("chs", "eng")
    ]
    targets = share_targets([*captions, video], config, mode="tmdb")
    assert [entry["target_relative_path"] for entry in targets] == [
        "Movies/Film/Film.2160p.chs.srt",
        "Movies/Film/Film.2160p.eng.srt",
        "Movies/Film/Film.2160p.mkv",
    ]
    assert all(entry["cloud_absolute"] for entry in targets)
