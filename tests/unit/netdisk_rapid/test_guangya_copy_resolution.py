"""Copy tasks use page/total directory observations, never upload task lookup."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager

import httpx
import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.providers.guangya_wire import GuangyaWireClient
from tests.unit.netdisk_rapid.test_guangya_self_share import COPY, CREDENTIAL, FILES, INFO, SOURCE, GuangyaScenario

pytestmark = pytest.mark.asyncio
UPLOAD_LOOKUP = "/userres/v1/file/get_info_by_task_id"


class PageScenario(GuangyaScenario):
    def __init__(self):
        super().__init__()
        self.before = {"list": [], "total": 0}
        self.after = None
        self.post_reads = 0
        self.changed_copy_id = None
        self.detail_changes = {}
        self.second_changes = {}
        self.task_detail = None

    def respond(self, request):
        path = request.url.path
        if path == INFO and json.loads(request.content).get("fileId") == "new-copy" and self.detail_changes:
            self.calls.append((path, json.loads(request.content)))
            return self.response({**self.saved, **self.detail_changes})
        if path not in {FILES, UPLOAD_LOOKUP} and not path.endswith("get_task_status"):
            return super().respond(request)
        body = json.loads(request.content)
        self.calls.append((path, body))
        assert request.headers["Authorization"] == "Bearer synthetic-access"
        if path == UPLOAD_LOOKUP:
            return httpx.Response(200, json={"code": 145, "msg": "upload task unavailable"})
        if path.endswith("get_task_status"):
            return self.response({"status": 2, **({"detail": self.task_detail} if self.task_detail is not None else {})})
        assert body == {"parentId": "temporary-dir", "page": 0, "pageSize": 2, "orderBy": 3, "sortType": 1}
        if not self.saved_exists:
            return self.response(self.before)
        self.post_reads += 1
        if self.after is not None:
            return self.response(self.after)
        entry = {**self.saved, "previewURL": f"https://example.invalid/dynamic-{self.post_reads}"}
        if self.changed_copy_id is not None and self.post_reads > 1:
            entry["fileId"] = self.changed_copy_id
        if self.post_reads > 1:
            entry.update(self.second_changes)
        return self.response({"list": [entry], "total": 1})


@asynccontextmanager
async def scenario():
    upstream = PageScenario()
    await upstream.http.aclose()
    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream.respond), trust_env=False) as http:
        yield upstream, GuangyaWireClient(http)


async def stage(wire):
    return await wire.stage_download(source=SOURCE, password=None, credential=CREDENTIAL)


async def test_copy_accepts_complete_page_total_without_cursor_and_ignores_unrelated_dynamic_fields():
    async with scenario() as (upstream, wire):
        assert await stage(wire) == {"file_id": "new-copy"}
        assert upstream.paths.count(COPY) == 1 and upstream.paths.count(FILES) == 3
        assert upstream.post_reads == 2 and UPLOAD_LOOKUP not in upstream.paths
        assert upstream.deleted == []


async def test_copy_task_never_uses_upload_task_file_lookup_even_after_legacy_empty_page():
    async with scenario() as (upstream, wire):
        upstream.before = {}
        assert await stage(wire) == {"file_id": "new-copy"}
        assert UPLOAD_LOOKUP not in upstream.paths
        assert upstream.paths.count(COPY) == 1


async def test_synchronous_file_receipt_also_requires_the_unique_directory_candidate():
    async with scenario() as (upstream, wire):
        upstream.before = {}
        upstream.receipt = {"fileId": "new-copy"}
        assert await stage(wire) == {"file_id": "new-copy"}
        assert upstream.post_reads == 2
        assert UPLOAD_LOOKUP not in upstream.paths


async def test_synchronous_receipt_cannot_override_a_different_directory_file():
    async with scenario() as (upstream, wire):
        upstream.before = {}
        upstream.receipt = {"fileId": "different-copy"}
        with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
            await stage(wire)
        assert upstream.paths.count(COPY) == 1 and upstream.deleted == []


@pytest.mark.parametrize(
    "page",
    [
        {},
        {"list": [], "total": 0},
        {"list": [], "total": 1},
        {"list": [{"fileId": "new-copy"}]},
        {"list": [{"fileId": "new-copy"}], "total": 2},
        {"list": [], "total": False},
        {"list": [], "total": 0.0},
    ],
)
async def test_incomplete_copy_result_is_preserved_without_selecting_or_deleting_a_file(page):
    async with scenario() as (upstream, wire):
        upstream.before = {}
        upstream.after = page
        with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
            await stage(wire)
        assert upstream.paths.count(COPY) == 1 and upstream.deleted == []
        assert UPLOAD_LOOKUP not in upstream.paths


@pytest.mark.parametrize("pagination", [{"cursor": 1}, {"cursor": None}, {"cursor": False}, {"hasMore": True}, {"nextCursor": 1}])
async def test_page_pagination_conflicts_cannot_authorize_the_candidate(pagination):
    async with scenario() as (upstream, wire):
        upstream.before = {}
        upstream.after = {"list": [upstream.saved], "total": 1, **pagination}
        with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
            await stage(wire)
        assert upstream.deleted == [] and upstream.paths.count(COPY) == 1


async def test_matching_file_among_two_entries_is_not_an_isolated_copy_result():
    async with scenario() as (upstream, wire):
        upstream.before = {}
        upstream.after = {"list": [upstream.saved, {**upstream.saved, "fileId": "other-file"}], "total": 2}
        with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
            await stage(wire)
        assert upstream.deleted == []


@pytest.mark.parametrize("file_id", ["another-copy", "source-1", "temporary-dir"])
async def test_two_directory_observations_must_identify_the_same_new_copy(file_id):
    async with scenario() as (upstream, wire):
        upstream.before = {}
        upstream.changed_copy_id = file_id
        with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
            await stage(wire)
        assert upstream.deleted == [] and upstream.paths.count(COPY) == 1


@pytest.mark.parametrize("changes", [{"parentId": "original-dir"}, {"fileSize": 5}, {"resType": 2}])
async def test_matching_directory_entry_cannot_hide_a_conflicting_file_detail(changes):
    async with scenario() as (upstream, wire):
        upstream.detail_changes = changes
        with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
            await stage(wire)
        assert upstream.post_reads == 1 and upstream.deleted == []


@pytest.mark.parametrize("changes", [{"parentId": "original-dir"}, {"fileSize": 5}, {"resType": 2}, {"fileName": "changed.mkv"}])
async def test_second_observation_cannot_change_the_same_file_id_metadata(changes):
    async with scenario() as (upstream, wire):
        upstream.second_changes = changes
        with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
            await stage(wire)
        assert upstream.post_reads == 2 and upstream.deleted == []


@pytest.mark.parametrize("code", [212, "212", False, True])
async def test_completed_status_with_error_detail_stops_before_file_lookup(code):
    async with scenario() as (upstream, wire):
        upstream.before = {}
        upstream.task_detail = {"code": code}
        with pytest.raises(NetdiskRapidError, match="NATIVE_PROVIDER_RESPONSE_INVALID"):
            await stage(wire)
        assert upstream.paths.count(FILES) == 1
        assert UPLOAD_LOOKUP not in upstream.paths and upstream.deleted == []
