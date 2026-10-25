"""Self shares may only stage a verified new copy of the bound account file."""

from __future__ import annotations

import json
from dataclasses import replace

import httpx
import pytest
import pytest_asyncio

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.providers.guangya_wire import GuangyaWireClient

pytestmark = pytest.mark.asyncio
SOURCE = {"id": "source-1", "share_id": "share-1", "name": "movie.mkv", "size": 4, "is_dir": False, "share_access_token": "share-access"}
CREDENTIAL = CredentialPayload({"access_token": "synthetic-access", "temp_dir_id": "temporary-dir"}, principal_key="synthetic-user")
SUMMARY = "/userres/v1/get_share_summary"
COPY = "/userres/v1/file/copy_file"
RESTORE = "/userres/v1/restore_share"
INFO = "/userres/v1/file/get_info_by_file_id"
FILES = "/userres/v1/file/get_file_list"


class GuangyaScenario:
    def __init__(self, *, owner: str = "synthetic-user") -> None:
        self.summary: object = {"msg": "success", "data": {"userId": owner}}
        self.original = {"fileId": "source-1", "fileName": "movie.mkv", "fileSize": 4, "resType": 1, "parentId": "original-dir"}
        self.directory = {"fileId": "temporary-dir", "fileName": "temporary", "resType": 2, "parentId": "0"}
        self.saved = {**self.original, "fileId": "new-copy", "parentId": "temporary-dir"}
        self.listing: object = {}
        self.receipt: object = {"taskId": "copy-task"}
        self.task_file_id = "new-copy"
        self.copy_fault = False
        self.saved_exists = False
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.deleted: list[str] = []
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.respond), trust_env=False)

    @property
    def paths(self) -> list[str]:
        return [path for path, _ in self.calls]

    def respond(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        path = request.url.path
        self.calls.append((path, body))
        if path == SUMMARY:
            assert body == {"shareId": "share-1"}
            assert "authorization" not in request.headers and "cookie" not in request.headers
            return httpx.Response(200, json=self.summary)
        assert request.headers["Authorization"] == "Bearer synthetic-access"
        if path.endswith("get_share_access_token"):
            return self.response({"accessToken": "share-access"})
        if path.endswith("get_share_page_files_list"):
            return self.response({"list": [self.original], "cursor": 0, "total": 1})
        if path == INFO:
            return self._file_info(body)
        if path == FILES:
            assert body == {"parentId": "temporary-dir", "page": 0, "pageSize": 2, "orderBy": 3, "sortType": 1}
            if self.saved_exists:
                return self.response({"list": [{**self.saved, "fileId": self.task_file_id}], "total": 1})
            return self.response(self.listing)
        return self._operation(path, body)

    def _operation(self, path, body):
        if path == COPY:
            assert body == {"fileIds": ["source-1"], "parentId": "temporary-dir"}
            self.saved_exists = True
            if self.copy_fault:
                raise httpx.ReadTimeout("synthetic copy receipt lost")
            return self.response(self.receipt)
        if path == RESTORE:
            return self._restore(body)
        if path.endswith("get_task_status"):
            assert body == {"taskId": "copy-task"}
            return self.response({"status": 2})
        if path.endswith("get_info_by_task_id"):
            assert body == {"taskId": "copy-task"}
            return self.response({"fileId": self.task_file_id})
        if path.endswith("get_res_download_url"):
            assert body == {"fileId": "new-copy"}
            return self.response({"signedURL": "https://download.guangyapan.com/new-copy"})
        if path.endswith("delete_file"):
            assert body == {"fileIds": ["new-copy"]}
            self.deleted.append("new-copy")
            self.saved_exists = False
            return self.response({})
        raise AssertionError(f"unexpected synthetic operation: {path}")

    def _file_info(self, body):
        assert set(body) == {"fileId"}
        if body["fileId"] == "source-1":
            return self.response(self.original)
        if body["fileId"] == "temporary-dir":
            return self.response(self.directory)
        assert body["fileId"] == self.task_file_id
        return self.response(self.saved)

    def _restore(self, body):
        assert body == {"accessToken": "share-access", "fileIds": ["source-1"], "parentId": "temporary-dir"}
        if isinstance(self.summary, dict) and self.summary.get("data", {}).get("userId") == CREDENTIAL.principal_key:
            return httpx.Response(200, json={"code": 204, "msg": "self share rejected", "data": {}})
        return self.response({"fileId": self.task_file_id})

    @staticmethod
    def response(data: object) -> httpx.Response:
        return httpx.Response(200, json={"msg": "success", "data": data})


@pytest_asyncio.fixture
async def scenario():
    upstream = GuangyaScenario()
    try:
        yield upstream
    finally:
        await upstream.http.aclose()


async def stage(scenario: GuangyaScenario, *, credential=CREDENTIAL, source=SOURCE):
    return await GuangyaWireClient(scenario.http).stage_download(source=source, password=None, credential=credential)


async def test_self_share_copies_downloads_and_deletes_only_the_new_file(scenario):
    wire = GuangyaWireClient(scenario.http)
    saved = await wire.stage_download(source=SOURCE, password=None, credential=CREDENTIAL)
    assert saved == {"file_id": "new-copy"}
    assert scenario.paths.count(COPY) == 1 and RESTORE not in scenario.paths
    assert scenario.paths.index(INFO) < scenario.paths.index(COPY)
    assert scenario.calls.count((INFO, {"fileId": "new-copy"})) == 1
    await wire.get_download_url(source=saved, password=None, credential=CREDENTIAL)
    await wire.delete_temp_resource(file_id=saved["file_id"], credential=CREDENTIAL)
    assert scenario.deleted == ["new-copy"] and not scenario.saved_exists
    assert scenario.original["fileId"] == "source-1"


async def test_other_account_share_keeps_the_restore_protocol(scenario):
    scenario.summary = {"code": 0, "data": {"userId": "another-user"}}
    assert await stage(scenario) == {"file_id": "new-copy"}
    assert scenario.paths == [SUMMARY, RESTORE]


@pytest.mark.parametrize("principal", [None, "", " synthetic-user "])
async def test_staging_requires_a_trustworthy_bound_identity(scenario, principal):
    with pytest.raises(NetdiskRapidError, match="ACCOUNT_PRINCIPAL_MISMATCH"):
        await stage(scenario, credential=replace(CREDENTIAL, principal_key=principal))
    assert scenario.paths == []


@pytest.mark.parametrize(
    "summary",
    [
        {},
        {"code": 0, "data": {}},
        {"msg": "success", "data": {"userId": 123}},
        {"msg": "success", "data": {"userId": True}},
        {"msg": "success", "data": {"userId": " synthetic-user "}},
        {"msg": "success", "data": []},
        {"code": True, "data": {"userId": "synthetic-user"}},
        {"code": 204, "data": {"userId": "synthetic-user"}},
        {"msg": "failed", "data": {"userId": "synthetic-user"}},
        {"msg": "success", "error": "rejected", "data": {"userId": "synthetic-user"}},
        {"msg": "success", "success": False, "data": {"userId": "synthetic-user"}},
    ],
)
async def test_invalid_owner_summary_stops_before_any_account_mutation(scenario, summary):
    scenario.summary = summary
    with pytest.raises(NetdiskRapidError, match="NATIVE_PROVIDER_RESPONSE_INVALID"):
        await stage(scenario)
    assert scenario.paths == [SUMMARY]


@pytest.mark.parametrize(
    "changes",
    [
        {"fileId": "other-file"},
        {"fileName": "changed.mkv"},
        {"fileSize": 5},
        {"fileSize": True},
        {"resType": 2},
        {"parentId": None},
    ],
)
async def test_self_share_original_metadata_mismatch_stops_before_copy(scenario, changes):
    scenario.original.update(changes)
    with pytest.raises(NetdiskRapidError, match="NATIVE_SOURCE_METADATA_CHANGED"):
        await stage(scenario)
    assert COPY not in scenario.paths and RESTORE not in scenario.paths


async def test_original_moved_into_the_temporary_directory_is_never_copied(scenario):
    scenario.original["parentId"] = "temporary-dir"
    with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
        await stage(scenario)
    assert COPY not in scenario.paths and RESTORE not in scenario.paths


@pytest.mark.parametrize("changes", [{"fileId": "different-dir"}, {"resType": 1}])
async def test_self_share_requires_the_exact_configured_directory(scenario, changes):
    scenario.directory.update(changes)
    with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
        await stage(scenario)
    assert COPY not in scenario.paths


@pytest.mark.parametrize("parent", ["0", "source-1", "original-dir"])
async def test_self_share_cannot_copy_into_root_or_source_location(scenario, parent):
    credential = CredentialPayload({**CREDENTIAL.values, "temp_dir_id": parent}, principal_key=CREDENTIAL.principal_key)
    with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
        await stage(scenario, credential=credential)
    assert COPY not in scenario.paths and RESTORE not in scenario.paths


@pytest.mark.parametrize(
    "listing",
    [
        {"list": [SOURCE]},
        {"list": [], "total": 1},
        {"list": [], "cursor": 2},
        {"list": None},
        {"unexpected": []},
        {"list": []},
        {"list": [], "cursor": 0},
        {"list": [], "total": False, "cursor": 0},
        {"list": [], "total": 0, "cursor": False},
        {"list": [], "total": 0.0, "cursor": 0},
        {"list": [], "total": 0, "cursor": 0.0},
        {"list": [], "total": 0, "cursor": None},
        {"list": [], "total": 0, "cursor": 0, "hasMore": True},
        {"list": [], "total": 0, "cursor": 0, "nextCursor": 1},
    ],
)
async def test_self_share_stops_for_nonempty_or_ambiguous_directory(scenario, listing):
    scenario.listing = listing
    with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
        await stage(scenario)
    assert COPY not in scenario.paths and RESTORE not in scenario.paths


@pytest.mark.parametrize(
    "listing", [{}, {"list": [], "total": 0}, {"list": [], "total": "0"}, {"list": [], "total": 0, "cursor": 0}, {"list": [], "total": "0", "cursor": "0"}]
)
async def test_self_share_accepts_only_confirmed_empty_directory_shapes(scenario, listing):
    scenario.listing = listing
    assert await stage(scenario) == {"file_id": "new-copy"}
    assert scenario.paths.count(COPY) == 1


@pytest.mark.parametrize("file_id", ["source-1", "temporary-dir", "0"])
async def test_self_share_never_returns_original_or_directory_as_a_cleanup_target(scenario, file_id):
    scenario.task_file_id = file_id
    with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
        await stage(scenario)
    assert scenario.paths.count(COPY) == 1 and scenario.deleted == []


@pytest.mark.parametrize("changes", [{"parentId": "original-dir"}, {"fileName": "changed.mkv"}, {"fileSize": 5}, {"resType": 2}])
async def test_self_share_verifies_new_copy_before_returning_cleanup_identity(scenario, changes):
    scenario.saved.update(changes)
    with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
        await stage(scenario)
    assert scenario.paths.count(COPY) == 1 and scenario.deleted == []


async def test_copy_response_loss_never_retries_or_falls_back_to_restore(scenario):
    scenario.copy_fault = True
    with pytest.raises(NetdiskRapidError, match="NATIVE_PROVIDER_UNAVAILABLE"):
        await stage(scenario)
    assert scenario.paths.count(COPY) == 1 and RESTORE not in scenario.paths and scenario.deleted == []
