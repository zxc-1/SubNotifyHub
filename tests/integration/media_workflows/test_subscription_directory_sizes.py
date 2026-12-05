import pytest

from services.media_workflows.stores.config import ConfigStore
from tests.integration.media_workflows.test_deep_workflow_parity import wire_organizer
from tests.integration.media_workflows.test_subscription_api import operator
from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _finish_subscription, _wire_manual_subscription
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("minimum", "maximum", "override", "accepted"),
    [
        (6, 10, {}, False),
        (6, 10, {"min_bytes": 0}, True),
        (1, 4, {}, False),
        (1, 4, {"max_bytes": 5}, True),
        (1, 10, {"max_bytes": 0}, False),
        (5, 5, {}, True),
        (6, 10, {"max_bytes": 5}, False),
    ],
)
async def test_subscription_run_inherits_size_limits_from_matching_directory(strm_db, minimum, maximum, override, accepted):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"episode": ("Show.S01E01.2160p.mkv", (1,))}, (-1,))
    await wire_organizer(commands, drive, runner)
    actor = operator()
    config = ConfigStore(commands.db)
    rules = [
        {
            "rule_id": identity,
            "priority": priority,
            "media_type": "tv",
            "include": {"title_keywords": titles} if titles else {},
            "title_template": "{title}",
            "file_template": "{title}.{episode_span}{extension}",
            "min_file_bytes": min_bytes,
            "max_file_bytes": max_bytes,
        }
        for identity, priority, titles, min_bytes, max_bytes in (
            ("other", 30, ["Different"], 20, 30),
            ("show", 20, ["Show"], minimum, maximum),
            ("fallback", 10, [], 1, 100),
        )
    ]
    async with commands.db.transaction() as tx:
        await config.update_in(tx, 2, {"organization": {"rules": rules}}, actor.key)
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {"file_filter": override})
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "run")

    # The enqueued job must continue using its own configuration revision.
    async with commands.db.transaction() as tx:
        await config.update_in(tx, 3, {"organization": {"rules": []}}, actor.key)
    result = (await _finish_subscription(runner, commands.jobs, receipt.job_id, now))["result"]
    (candidate,) = result["search"]["candidates"]
    assert candidate["reason_code"] == (None if accepted else "FILE_SIZE_FILTERED")
    assert result["counts"]["verified"] == int(accepted)
    assert (("receive", "episode") in drive.calls) is accepted
    if accepted:
        saved = await drive.stat("binding", "received-episode")
        assert saved.name == "Show.S01E01.mkv"
        assert (await drive.stat("binding", saved.parent_id)).name == "Season 01"


@pytest.mark.asyncio
async def test_preview_and_inventory_use_the_same_inherited_directory_limit(strm_db):
    from dataclasses import replace

    from application.usecases.media_workflows.transfer_jobs import record_inventory_file
    from domain.media_workflows.library import CloudEntry, EpisodeKey

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"episode": ("Show.S01E01.2160p.mkv", (1,))}, (-1,))
    await wire_organizer(commands, drive, runner)
    pipeline = runner._registry.handler("subscription.run").__self__
    search = pipeline.search
    search.catalog = pipeline.metadata
    search.register(runner._registry)
    config = ConfigStore(commands.db)
    async with commands.db.transaction() as tx:
        await config.update_in(
            tx,
            2,
            {
                "organization": {
                    "rules": [{"rule_id": "show", "media_type": "tv", "min_file_bytes": 6, "title_template": "{title}", "file_template": "{title}{extension}"}]
                }
            },
            "admin:test",
        )
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    binding, root = item["target"]["binding_id"], item["target"]["root_id"]
    existing = CloudEntry(binding, "small", root, "Show.S01E01.2160p.old.mkv", False, 5, "a" * 40, None, None)
    drive.add(existing)
    async with commands.db.transaction() as tx:
        await record_inventory_file(tx, existing, (EpisodeKey("tv", 99, 1, 1),), now[0])
    _, receipt = await search.preview(await commands._context(actor, None), "preview", item["subscription_id"], item["revision"])
    job = await _finish_subscription(runner, commands.jobs, receipt["job_id"], now)
    (candidate,) = job["result"]["candidates"]
    assert candidate["reason_code"] == "FILE_SIZE_FILTERED"
    drive.sources["episode"] = replace(drive.sources["episode"], size=7)
    job = await _finish_subscription(runner, commands.jobs, (await commands.run(actor, item["subscription_id"], item["revision"], "run")).job_id, now)
    assert job["result"]["counts"]["verified"] == 1, (job["result"], drive.calls)
    assert ("receive", "episode") in drive.calls
    assert (await drive.stat(binding, "received-episode")).name == "Show.mkv"
