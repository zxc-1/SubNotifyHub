"""After its first round, a subscription reads its own folders below the target root, not every directory of the library."""

import hashlib

import pytest

from domain.media_workflows.library import CloudEntry
from domain.media_workflows.states import TERMINAL_JOB_STATES
from tests.integration.media_workflows.test_subscription_api import operator
from tests.integration.media_workflows.test_subscription_pipeline import (
    _activate_manual_subscription,
    _finish_subscription,
    _wire_manual_subscription,
)
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


def folder(file_id, parent, name):
    return CloudEntry("binding", file_id, parent, name, True, 0, None, None, None)


def video(file_id, parent, name):
    return CloudEntry("binding", file_id, parent, name, False, 5, hashlib.sha1(file_id.encode()).hexdigest(), None, 1)


def listed(drive):
    return {call[2] for call in drive.calls if call[0] == "list"}


async def run_round(commands, runner, now, item, key):
    current = await commands.get(operator(), item["subscription_id"])
    receipt = await commands.run(operator(), item["subscription_id"], current["revision"], key)
    return await _finish_subscription(runner, commands.jobs, receipt.job_id, now)


@pytest.mark.asyncio
async def test_a_round_lists_the_root_and_the_subscriptions_own_folder_but_not_other_shows(strm_db):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {}, (-2, -1))
    for entry in (
        folder("show", "root", "Show (2024)"),
        folder("show-season", "show", "Season 1"),
        video("e01", "show-season", "Show.S01E01.1080p.mkv"),
        video("e02", "root", "Show.S01E02.1080p.mkv"),
        folder("other", "root", "Other (2020)"),
        folder("other-season", "other", "Season 1"),
        video("other-e01", "other-season", "Other.S01E01.1080p.mkv"),
        folder("drama", "root", "国产剧"),
        folder("elsewhere", "drama", "Elsewhere (2019)"),
    ):
        drive.add(entry)
    item = await _activate_manual_subscription(commands, operator(), {"mode": "explicit", "seasons": [1]}, {})
    first = await run_round(commands, runner, now, item, "first-round")
    assert first["state"] == "succeeded" and first["result"]["counts"]["verified"] == 2, first
    # The first round on a target reads all of it, so episodes kept anywhere below it are found and indexed.
    assert listed(drive) == {"root", "show", "show-season", "other", "other-season", "drama", "elsewhere"}
    drive.calls.clear()
    later = await run_round(commands, runner, now, item, "scoped-round")
    assert later["state"] == "succeeded" and later["result"]["counts"]["verified"] == 2, later
    # Later rounds read the root and the folder named after the show; other shows and categories are not read.
    assert listed(drive) == {"root", "show", "show-season"}


@pytest.mark.asyncio
async def test_existing_episodes_in_the_category_folder_of_an_organization_rule_are_found(strm_db):
    from services.media_workflows.stores.config import ConfigStore

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {}, (-1,))
    config = ConfigStore(commands.db)
    rule = {"rule_id": "drama", "media_type": "tv", "category_template": "国产剧", "title_template": "{title} ({year})"}
    revision = (await config.get())["revision"]
    async with commands.db.transaction() as tx:
        await config.update_in(tx, revision, {"organization": {"rules": [rule]}}, "admin:test")
    for entry in (
        folder("drama", "root", "国产剧"),
        folder("elsewhere", "drama", "Elsewhere (2019)"),
        folder("elsewhere-season", "elsewhere", "Season 1"),
        folder("western", "root", "欧美剧"),
    ):
        drive.add(entry)
    item = await _activate_manual_subscription(commands, operator(), {"mode": "explicit", "seasons": [1]}, {})
    first = await run_round(commands, runner, now, item, "first-round")
    assert first["state"] in TERMINAL_JOB_STATES and first["result"]["counts"]["verified"] == 0, first
    # The episode appears in the folder the organization rule puts the show in, for example organized there by another tool.
    for entry in (
        folder("show", "drama", "Show (2024)"),
        folder("show-season", "show", "Season 1"),
        video("e01", "show-season", "Show.S01E01.1080p.mkv"),
    ):
        drive.add(entry)
    drive.calls.clear()
    later = await run_round(commands, runner, now, item, "category-round")
    assert later["state"] == "succeeded" and later["result"]["counts"]["verified"] == 1, later
    assert listed(drive) == {"root", "drama", "show", "show-season"}


@pytest.mark.asyncio
async def test_a_folder_holding_indexed_episodes_stays_in_scope_whatever_it_is_called(strm_db):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {}, (-2, -1))
    for entry in (
        folder("archive", "root", "Archive"),
        folder("year", "archive", "2019"),
        folder("kept", "year", "剧集X"),
        folder("kept-season", "kept", "Season 1"),
        video("e01", "kept-season", "Show.S01E01.1080p.mkv"),
        folder("old", "archive", "Old"),
        folder("old-season", "old", "Season 1"),
    ):
        drive.add(entry)
    item = await _activate_manual_subscription(commands, operator(), {"mode": "explicit", "seasons": [1]}, {})
    first = await run_round(commands, runner, now, item, "first-round")
    assert first["result"]["counts"]["verified"] == 1, first
    # A later episode put into the same show folder by hand is found by the round that reads that folder.
    drive.add(video("e02", "kept-season", "Show.S01E02.1080p.mkv"))
    drive.calls.clear()
    later = await run_round(commands, runner, now, item, "indexed-round")
    assert later["state"] == "succeeded" and later["result"]["counts"]["verified"] == 2, later
    assert listed(drive) == {"root", "archive", "year", "kept", "kept-season"}


@pytest.mark.asyncio
async def test_a_new_target_is_read_whole_once_again(strm_db):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {}, (-1,))
    for entry in (folder("other", "root", "Other (2020)"), folder("library", "root", "Library"), folder("unrelated", "library", "Unrelated")):
        drive.add(entry)
    item = await _activate_manual_subscription(commands, operator(), {"mode": "explicit", "seasons": [1]}, {})
    await run_round(commands, runner, now, item, "first-round")
    await commands.db.execute("UPDATE mw_subscriptions SET target_root_id='library',revision=revision+1 WHERE subscription_id=?", (item["subscription_id"],))
    drive.calls.clear()
    moved = await run_round(commands, runner, now, item, "new-target")
    assert moved["state"] in TERMINAL_JOB_STATES, moved
    assert listed(drive) == {"library", "unrelated"}
