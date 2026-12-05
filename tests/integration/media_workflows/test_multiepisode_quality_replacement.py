from types import SimpleNamespace

import pytest

from domain.media_workflows.library import CloudEntry
from ports.app_context import bind_ctx, reset_ctx
from tests.integration.media_workflows.test_directory_analysis_surface import created, directory, wait_for_result

__all__ = ["directory"]
pytestmark = pytest.mark.asyncio

_SERIES = {
    "id": 20,
    "name": "Example",
    "first_air_date": "2025-01-01",
    "seasons": [{"season_number": 1, "episode_count": 3, "air_date": "2025-01-01"}],
}
_INCOMING = "Example.S01E01-E02.1080p.mkv"


class SeriesCatalog:
    async def search(self, media_type, *, query, year=None):
        return {"results": [_SERIES] if (media_type, query) == ("tv", "Example") else []}

    async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
        assert (media_type, tmdb_id) == ("tv", 20)
        return _SERIES

    async def get_json(self, path):
        assert path == "/tv/20/season/1"
        return {"season_number": 1, "episodes": [{"episode_number": number} for number in range(1, 4)]}


async def _plan(client, runtime, binding, workflow):
    if workflow == "organize":
        scan = await created(client, "/api/media/scans", "scan", {"binding_id": binding, "root_id": "source-dir"})
        snapshot = (await wait_for_result(client, runtime, scan))["snapshot_id"]
        analysis = await created(client, "/api/media/analyses", "analysis", {"snapshot_id": snapshot, "mode": "tmdb"})
        await wait_for_result(client, runtime, analysis)
        route = "/api/media/organization-plans"
        body = {
            "analysis_id": analysis,
            "analysis_revision": 1,
            "selection": {"filter": {"decision": "auto"}},
            "operation_mode": "copy",
            "rename": True,
        }
    else:

        async def page(credential, parent_id, cursor):
            return [{"id": "source", "name": _INCOMING, "is_dir": False, "size": 200}], None, True

        runtime.share_workbench.sources = SimpleNamespace(page=page)
        analysis = await created(client, "/api/media/share-analyses", "analysis", {"url": "https://115.com/s/fixture", "binding_id": binding, "mode": "tmdb"})
        await wait_for_result(client, runtime, analysis)
        analysis_route = f"/api/media/share-analyses/{analysis}"
        revision = (await client.get(analysis_route)).json()["data"]["revision"]
        (leaf,) = (await client.get(analysis_route + "/files", params={"decision": "auto"})).json()["data"]["items"]
        route = analysis_route + "/receive-plans"
        body = {"expected_revision": revision, "binding_id": binding, "selection": {"entry_keys": [leaf["entry_key"]]}}
    job = await created(client, route, "plan", {**body, "target_root_id": "9"})
    return (await wait_for_result(client, runtime, job))["plan_id"]


@pytest.mark.parametrize("workflow", ["organize", "share"])
@pytest.mark.parametrize(
    ("old_releases", "replaced"),
    [
        pytest.param(["S01E01.2160p", "S01E02.720p", "S01E02-E03.720p"], {"old-1"}, id="partial-coverage"),
        pytest.param(["S01E01.2160p", "S01E02.2160p"], None, id="joint-coverage"),
        pytest.param(["S01E01-E03.2160p"], None, id="larger-release-covers-all"),
    ],
)
async def test_multiepisode_quality_uses_all_covered_slots(directory, workflow, old_releases, replaced):
    async with directory() as (client, runtime, binding):
        for identifier, parent, name in [
            ("source-dir", "0", "Source"),
            ("series", "9", "Example (2025)"),
            ("season", "series", "Season 01"),
        ]:
            runtime.drive.add(CloudEntry(binding, identifier, parent, name, True, 0, None, None, None))
        runtime.drive.add(CloudEntry(binding, "incoming", "source-dir", _INCOMING, False, 200, None, None, None))
        for index, release in enumerate(old_releases):
            runtime.drive.add(CloudEntry(binding, f"old-{index}", "season", f"Example.{release}.mkv", False, 100, None, None, None))
        token = bind_ctx(SimpleNamespace(tmdb_gateway=SeriesCatalog()))
        try:
            plan_id = await _plan(client, runtime, binding, workflow)
        finally:
            reset_ctx(token)
        plan = await runtime.plans.get(plan_id)
        assert not plan["conflicts"], plan
        actions = (await runtime.plans.actions(plan_id))["items"]
        if replaced is None:
            assert [(action["kind"], action["after"].get("reason_code")) for action in actions] == [("skip", "QUALITY_NOT_BETTER")], actions
        else:
            replacement = next((action["after"]["replacement"] for action in actions if "replacement" in action["after"]), None)
            assert replacement is not None, actions
            assert {entry["file_id"] for entry in replacement["old_files"]} == replaced
