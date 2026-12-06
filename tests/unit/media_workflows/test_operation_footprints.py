"""一个结果不明的操作只挡住动同一条目、同一目录里同名位置的任务；认不出的操作照旧挡住整个账号。"""

import pytest

from services.media_workflows.library.footprints import (
    directory_action_keys,
    entry,
    listing,
    operation_keys,
    organize_action_keys,
    overlaps,
    slot,
)


def _file(file_id, parent_id, name, *, is_dir=False):
    return {"binding_id": "b", "file_id": file_id, "parent_id": parent_id, "name": name, "is_dir": is_dir, "size": 0 if is_dir else 5, "sha1": None}


EPISODE = _file("ep", "show", "Show.S01E01.mkv")
SEASON = _file("season", "show", "Season 1", is_dir=True)


@pytest.mark.parametrize(
    ("kind", "intent", "expected"),
    [
        (
            "delete",
            {"operation": "delete", "binding_id": "b", "before": EPISODE, "after": None, "source_tree": []},
            {entry("ep"), slot("show", "show.s01e01.MKV")},
        ),
        (
            "delete",
            {"operation": "delete", "binding_id": "b", "before": SEASON, "after": None, "source_tree": []},
            {entry("season"), slot("show", "Season 1"), listing("season")},
        ),
        (
            "move",
            {"operation": "move", "binding_id": "b", "before": EPISODE, "after": {**EPISODE, "parent_id": "season"}, "source_tree": []},
            {entry("ep"), slot("show", EPISODE["name"]), slot("season", EPISODE["name"])},
        ),
        (
            "refetch.rename",
            {"operation": "rename", "binding_id": "b", "before": EPISODE, "after": {**EPISODE, "name": "Old.mkv"}, "source_tree": []},
            {entry("ep"), slot("show", EPISODE["name"]), slot("show", "Old.mkv")},
        ),
        (
            "mkdir",
            {"operation": "mkdir", "binding_id": "b", "before": None, "after": {"parent_id": "show", "name": "Season 2"}, "source_tree": []},
            {slot("show", "Season 2")},
        ),
        (
            "copy",
            {
                "operation": "copy",
                "binding_id": "b",
                "before": SEASON,
                "after": {**SEASON, "file_id": None, "parent_id": "backup"},
                "source_tree": [SEASON, _file("extras", "season", "Extras", is_dir=True), EPISODE],
            },
            {
                entry("season"),
                slot("show", "Season 1"),
                slot("backup", "Season 1"),
                listing("season"),
                entry("extras"),
                listing("extras"),
                entry("ep"),
            },
        ),
        (
            "subscription.delete",
            {"operation": "delete", "binding_id": "b", "before": EPISODE, "after": None, "source_tree": []},
            {entry("ep"), slot("show", EPISODE["name"])},
        ),
        (
            "move",
            {"binding_id": "b", "kind": "move", "parent_id": "season", "name": "Show - S01E01.mkv", "before": EPISODE, "staging": False},
            {entry("ep"), slot("show", EPISODE["name"]), slot("season", "Show - S01E01.mkv")},
        ),
        ("mkdir", {"binding_id": "b", "kind": "mkdir", "parent_id": "show", "name": "Season 1", "before": {"parent_id": "show"}}, {slot("show", "Season 1")}),
        (
            "share.destination.move",
            {"binding_id": "b", "kind": "move", "parent_id": "season", "name": "E01.mkv", "source": _file("got", "stage", "E01.mkv")},
            {entry("got"), slot("stage", "E01.mkv"), slot("season", "E01.mkv")},
        ),
        ("share.destination.mkdir", {"binding_id": "b", "kind": "mkdir", "parent_id": "root", "name": "Show"}, {slot("root", "Show")}),
        ("organization.remove_source_dir", SEASON, {entry("season"), slot("show", "Season 1"), listing("season")}),
        (
            "organization.remove_stage",
            _file("stage", "show", "_mw_stage_0123", is_dir=True),
            {entry("stage"), slot("show", "_mw_stage_0123"), listing("stage")},
        ),
        ("organization.remove_source_file", {**EPISODE, "relative_path": "x"}, {entry("ep"), slot("show", EPISODE["name"])}),
        ("organization.replace_old", EPISODE, {entry("ep"), slot("show", EPISODE["name"])}),
        ("emby.cloud_delete", {**EPISODE, "pickcode": "p"}, {entry("ep"), slot("show", EPISODE["name"])}),
        ("playback.delete", {"binding_id": "b", "entry": EPISODE}, {entry("ep"), slot("show", EPISODE["name"])}),
        ("playback.delete_stage", {"binding_id": "b", "entry": SEASON}, {entry("season"), slot("show", "Season 1"), listing("season")}),
        (
            "playback.copy",
            {"binding_id": "b", "source": EPISODE, "parent_id": "stage"},
            {entry("ep"), slot("show", EPISODE["name"]), slot("stage", EPISODE["name"])},
        ),
        ("staging.mkdir", {"binding_id": "b", "parent_id": "root", "name": "_mw_staging_1"}, {slot("root", "_mw_staging_1")}),
        ("playback.root.mkdir", {"binding_id": "b", "parent_id": "root", "name": "play"}, {slot("root", "play")}),
        (
            "transfer.promote",
            {"binding_id": "b", "target_parent_id": "root", "entry": _file("got", "stage", "E01.mkv")},
            {entry("got"), slot("stage", "E01.mkv"), slot("root", "E01.mkv")},
        ),
        ("share.receive", {"binding_id": "b", "target_parent_id": "stage", "name": "E01.mkv", "source_file_id": "s"}, {slot("stage", "E01.mkv")}),
        ("offline.add", {"binding_id": "b", "target_parent_id": "stage", "infohash": "h"}, {listing("stage")}),
        ("rapid.transfer", {"target_binding_id": "b", "target_parent_id": "root", "candidate_id": "c"}, {listing("root")}),
    ],
)
def test_footprint_names_the_entries_and_directory_slots_an_operation_can_change(kind, intent, expected):
    assert operation_keys(kind, intent) == frozenset(expected)


@pytest.mark.parametrize("kind", ["write_strm", "relocate_strm", "remove_strm", "strm.convert", "cloud_recycle_bin_clear"])
def test_local_writes_and_recycle_bin_clears_change_no_cloud_directory(kind):
    assert operation_keys(kind, {"binding_id": "b", "path_key": "/strm/a.strm"}) == frozenset()


@pytest.mark.parametrize(
    ("kind", "intent"),
    [
        ("something.new", {"binding_id": "b", "parent_id": "root", "name": "x"}),
        ("move", {"binding_id": "b", "kind": "move", "parent_id": "root", "name": "x", "before": {"name": "x"}}),
        ("transfer.promote", {"binding_id": "b", "target_parent_id": "root"}),
        ("delete", {"operation": "delete", "binding_id": "b", "before": None, "after": None, "source_tree": []}),
        ("share.receive", {"binding_id": "b", "name": "E01.mkv"}),
    ],
)
def test_an_operation_whose_paths_cannot_be_read_holds_the_whole_account(kind, intent):
    assert operation_keys(kind, intent) is None


def test_paths_overlap_on_the_same_entry_or_slot_or_a_whole_listing_of_that_directory():
    moved = frozenset({entry("ep"), slot("show", "E01.mkv"), slot("season", "E01.mkv")})
    assert overlaps(moved, frozenset({entry("ep")}))
    assert overlaps(moved, frozenset({slot("season", "e01.MKV")}))
    assert overlaps(moved, frozenset({listing("season")}))
    assert overlaps(frozenset({listing("show")}), moved)
    assert not overlaps(moved, frozenset({slot("season", "E02.mkv"), entry("other")}))
    assert not overlaps(moved, frozenset({listing("elsewhere"), slot("show", "E02.mkv")}))
    assert not overlaps(moved, frozenset())


@pytest.mark.asyncio
async def test_an_unsettled_operation_holds_back_other_jobs_on_its_paths_but_never_its_own_job(tmp_path):
    from services.media_workflows.db import Db
    from services.media_workflows.library.footprints import blocking_operation_in
    from services.media_workflows.migrations import apply_migrations
    from services.media_workflows.stores.jobs import JobStore
    from tests.media_workflows_support import unsettled_operation

    path = tmp_path / "footprints.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        for binding in ("b", "elsewhere"):
            await db.execute(
                "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) VALUES (?,'pan115',?,'env','verified',0)",
                (binding, binding),
            )
        moved = {"operation": "move", "binding_id": "b", "before": EPISODE, "after": {**EPISODE, "parent_id": "season"}, "source_tree": []}
        holder = await unsettled_operation(db, JobStore(db), "move", moved, binding_id="b")
        into_season = frozenset({slot("season", EPISODE["name"])})
        async with db.transaction() as tx:
            held = await blocking_operation_in(tx, "b", "another-job", into_season)
            assert held is not None and (held["job_id"], held["kind"]) == (holder, "move")
            assert await blocking_operation_in(tx, "b", "another-job", None) is not None
            assert await blocking_operation_in(tx, "b", "another-job", frozenset({slot("season", "E02.mkv")})) is None
            assert await blocking_operation_in(tx, "elsewhere", "another-job", into_season) is None
            # The job that sent the operation settles it in its own control check, so it never waits on itself.
            assert await blocking_operation_in(tx, "b", holder, into_season) is None
            assert await blocking_operation_in(tx, "b", holder, None) is None
    finally:
        await db.close()


def test_plan_actions_hold_their_sources_and_the_existing_directories_they_write_into():
    move = organize_action_keys("move", EPISODE, {"parent_id": "season", "name": "E01.mkv"})
    assert move == {entry("ep"), slot("show", EPISODE["name"]), slot("season", "E01.mkv")}
    # A folder created by the same plan cannot hold anything of another job yet; its parent's slot is covered by the mkdir.
    assert organize_action_keys("move", EPISODE, {"parent_id": None, "parent_action_id": "action_0", "name": "E01.mkv"}) == {
        entry("ep"),
        slot("show", EPISODE["name"]),
    }
    assert organize_action_keys("mkdir", {"parent_id": "show"}, {"parent_id": "show", "name": "Season 1"}) == {slot("show", "Season 1")}
    assert organize_action_keys("skip", EPISODE, {"parent_id": "show", "name": EPISODE["name"]}) == {entry("ep")}
    assert directory_action_keys("rename", EPISODE, {**EPISODE, "name": "New.mkv"}) == {entry("ep"), slot("show", EPISODE["name"]), slot("show", "New.mkv")}
