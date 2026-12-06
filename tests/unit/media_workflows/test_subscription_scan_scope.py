"""Which folders a subscription round scans: the ones already holding its files, and the way there from the root."""

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from domain.media_workflows.search import SearchQuery
from services.media_workflows.config import OrganizationConfig
from tests.media_workflows_fake_drive import FakeDrive

ITEM = {"media_type": "tv", "tmdb_id": 99, "target": {"binding_id": "b", "root_id": "root"}}
METADATA = {
    "canonical": {"title": "节目", "year": 2024},
    "episodes": [{"episode": {"media_type": "tv", "tmdb_id": 99, "season": 1, "episode": 1}, "air_at_ms": 1}],
}


def folder(file_id, parent, name):
    return CloudEntry("b", file_id, parent, name, True, 0, None, None, None)


def held(file_id, parent, **extra):
    return {"binding_id": "b", "file_id": file_id, "parent_id": parent, "name": f"{file_id}.mkv", "size": 5, "sha1": None, **extra}


def query():
    return SearchQuery("tv", 99, "节目", "Show", 2024, (1,), (), (), (), (), ("share",), False, aliases=("The Program", "!!"))


@pytest.mark.asyncio
async def test_folders_holding_the_files_are_selected_and_the_folders_above_them_lead_there():
    from application.usecases.media_workflows.subscription_scan_scope import subscription_scan_filter

    drive = FakeDrive()
    for entry in (
        folder("show", "root", "节目 (2024)"),
        folder("s1", "show", "Season 1"),
        folder("archive", "root", "Archive"),
        folder("year", "archive", "2019"),
        folder("kept", "year", "剧集X"),
        folder("loose-season", "root", "Season 2"),
        folder("top", "0", "Top"),
    ):
        drive.add(entry)
    files = {
        "a": held("a", "s1"),
        "a2": held("a2", "s1"),
        "b": held("b", "kept"),
        "c": held("c", "loose-season"),
        "d": held("d", "root"),
        "e": held("e", "gone"),
        "f": held("f", "top"),
        "g": held("g", "elsewhere", classified_path="剧集/节目 (2024)/g.mkv"),
    }
    selection = await subscription_scan_filter(drive, ITEM, METADATA, query(), OrganizationConfig(), files)
    # A file in a season folder is held by the show folder above it; a season folder right in the root holds its own files.
    assert selection.directories == {"show", "kept", "loose-season"}
    assert selection.via == {"archive", "year"}
    assert selection.paths == {("节目 (2024)",)}
    assert selection.titles == {"节目", "show", "theprogram"}
    assert selection.tmdb_id == 99
    # Each folder is read once; files in the root and absolute deliveries need no lookup, and a removed folder or one outside
    # the root selects nothing.
    stats = [call[2] for call in drive.calls if call[0] == "stat"]
    assert sorted(stats) == sorted({"s1", "show", "kept", "year", "archive", "loose-season", "gone", "top"})


@pytest.mark.asyncio
async def test_a_folder_that_cannot_be_read_now_fails_the_round_instead_of_narrowing_its_scan():
    from application.usecases.media_workflows.subscription_scan_scope import subscription_scan_filter

    drive = FakeDrive()

    async def limited(binding_id, file_id):
        raise MediaWorkflowError("PROVIDER_RATE_LIMITED", "读目录受限", retryable=True)

    drive.stat = limited
    with pytest.raises(MediaWorkflowError) as err:
        await subscription_scan_filter(drive, ITEM, METADATA, query(), OrganizationConfig(), {"a": held("a", "s1")})
    assert err.value.code == "PROVIDER_RATE_LIMITED"
