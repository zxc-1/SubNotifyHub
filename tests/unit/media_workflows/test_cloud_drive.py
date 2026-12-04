import json
from hashlib import sha1
from urllib.parse import parse_qs

import httpx
import pytest

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.cloud_drive import CloudDrive

pytestmark = pytest.mark.asyncio


def quark_listing(*rows, total=None):
    return httpx.Response(200, json={"code": 0, "status": 200, "data": {"list": rows}, "metadata": {"_total": len(rows) if total is None else total}})


def quark_entry(file_id, parent="0", name="Film.mkv", directory=False):
    return {"fid": file_id, "pdir_fid": parent, "file_name": name, "dir": directory, "size": 0 if directory else 21, "sha1": "a" * 40}


@pytest.mark.parametrize(
    ("provider", "account_host", "drive_host", "product"),
    [
        ("quark", "pan.quark.cn", "drive.quark.cn", "ucpro"),
        ("uc", "drive.uc.cn", "pc-api.uc.cn", "UCBrowser"),
    ],
)
async def test_quark_family_verifies_binding_and_paginates(provider, account_host, drive_host, product):
    principal = ["user-a"]

    def respond(request):
        assert request.headers["cookie"] == "session=fixture"
        if request.url.host == account_host:
            assert request.url.path == "/account/info"
            return httpx.Response(200, json={"success": True, "data": {"user_id": principal[0]}})
        assert request.url.host == drive_host and request.url.path.endswith("/file/sort")
        assert request.url.params["pr"] == product and request.url.params["pdir_fid"] == "0"
        page = request.url.params["_page"]
        return quark_listing(quark_entry("film1" if page == "1" else "film2"), total=2)

    drive = CloudDrive(provider, "binding-a", {"cookie": "session=fixture"}, transport=httpx.MockTransport(respond))
    try:
        first = await drive.probe()
        assert len(first) == 64 and "user-a" not in first
        first_page = await drive.list_page("binding-a", "0", None, 1)
        last = await drive.list_page("binding-a", "0", first_page.next_cursor, 1)
        assert not first_page.complete and last.complete
        assert [(entry.binding_id, entry.file_id, entry.sha1) for entry in first_page.entries + last.entries] == [
            ("binding-a", "film1", "a" * 40),
            ("binding-a", "film2", "a" * 40),
        ]
        with pytest.raises(MediaWorkflowError, match="账号") as exc:
            await drive.list_page("binding-b", "0", None, 1)
        assert exc.value.code == "ACCOUNT_IDENTITY_CHANGED"
        principal[0] = "user-b"
        with pytest.raises(MediaWorkflowError) as exc:
            await drive.verify_binding("binding-a")
        assert exc.value.code == "ACCOUNT_IDENTITY_CHANGED"
    finally:
        await drive.close()


async def test_quark_family_rejects_cross_parent_and_unstable_pagination():
    state = [False]

    def respond(request):
        if request.url.path == "/account/info":
            return httpx.Response(200, json={"success": True, "data": {"user_id": "sample"}})
        parent = "elsewhere" if state[0] else "0"
        if request.url.params["_page"] == "2":
            return quark_listing(quark_entry("other"), total=3)
        return quark_listing(quark_entry("file", parent=parent), total=2)

    drive = CloudDrive("quark", "binding", {"cookie": "session=fixture"}, transport=httpx.MockTransport(respond))
    try:
        first = await drive.list_page("binding", "0", None, 1)
        with pytest.raises(MediaWorkflowError) as exc:
            await drive.list_page("binding", "0", first.next_cursor, 1)
        assert exc.value.code == "SCAN_INCOMPLETE"
        state[0] = True
        with pytest.raises(MediaWorkflowError) as exc:
            await drive.list_page("binding", "0", None, 1)
        assert exc.value.code == "SCAN_INCOMPLETE"
    finally:
        await drive.close()


async def test_quark_write_loss_is_uncertain_and_is_not_reissued():
    writes = []

    def respond(request):
        if request.url.path == "/account/info":
            return httpx.Response(200, json={"success": True, "data": {"user_id": "sample"}})
        assert request.url.path.endswith("/file")
        writes.append(json.loads(request.content))
        raise httpx.ReadTimeout("response lost", request=request)

    drive = CloudDrive("quark", "binding", {"cookie": "session=fixture"}, transport=httpx.MockTransport(respond))
    try:
        with pytest.raises(MediaWorkflowError) as exc:
            await drive.mkdir("binding", "0", "Library", "operation")
        assert exc.value.code == "OPERATION_OUTCOME_UNKNOWN" and not exc.value.retryable
        assert writes == [{"dir_init_lock": False, "dir_path": "", "file_name": "Library", "pdir_fid": "0"}]
        with pytest.raises(MediaWorkflowError) as exc:
            await drive.delete("binding", "0", "operation")
        assert exc.value.code == "VALIDATION_ERROR"
    finally:
        await drive.close()


async def test_cloud189_signed_root_listing_and_capacity():
    seen = []

    def respond(request):
        assert request.url.host == "api.cloud.189.cn" and request.headers["SessionKey"] == "fixture"
        date = request.headers["Date"]
        material = f"SessionKey=fixture&Operate={request.method}&RequestURI={request.url.path}&Date={date}"
        import hmac

        assert request.headers["Signature"] == hmac.new(b"signing-key", material.encode(), sha1).hexdigest().upper()
        if request.url.path == "/getUserInfo.action":
            return httpx.Response(200, json={"res_code": 0, "userId": 456, "cloudCapacityInfo": {"totalSize": 100, "usedSize": 19}})
        assert request.url.path == "/listFiles.action" and request.url.params["folderId"] == "-11"
        seen.append(request.url.params["pageNum"])
        rows = [{"id": 42, "name": "Series.mkv", "size": 21}] if len(seen) == 1 else []
        return httpx.Response(200, json={"res_code": 0, "fileListAO": {"fileList": rows, "folderList": []}})

    drive = CloudDrive("cloud189", "binding", {"session_key": "fixture", "session_secret": "signing-key"}, transport=httpx.MockTransport(respond))
    try:
        assert len(await drive.verify_binding("binding")) == 64
        first = await drive.list_page("binding", "0", None, 1)
        assert (first.entries[0].file_id, first.entries[0].parent_id, first.entries[0].size) == ("42", "0", 21)
        empty = await drive.list_page("binding", "0", first.next_cursor, 1)
        assert empty.complete and empty.next_cursor is None and not empty.entries
        assert await drive.free_space_bytes("binding") == 81
        assert seen == ["1", "2"]
    finally:
        await drive.close()


@pytest.mark.parametrize("provider", ["quark", "uc", "cloud189"])
@pytest.mark.parametrize("children", ["empty", "nonempty", "incomplete"])
async def test_delete_checks_empty_directory_under_write_lock(provider, children):
    deleted = []

    def respond(request):
        cloud189 = provider == "cloud189"
        if request.url.path == "/getUserInfo.action":
            return httpx.Response(200, json={"res_code": 0, "userId": "sample"})
        if request.url.path == "/account/info":
            return httpx.Response(200, json={"success": True, "data": {"user_id": "sample"}})
        if request.url.path == "/listFiles.action" or request.url.path.endswith("/file/sort"):
            parent = request.url.params["folderId" if cloud189 else "pdir_fid"]
            if parent in ("0", "-11"):
                rows = [] if deleted else [quark_entry("42", name="Selected", directory=True)]
            elif children == "incomplete":
                return httpx.Response(503, json={})
            else:
                rows = [] if children == "empty" else [quark_entry("43", parent="42", name="Unselected")]
            if cloud189:
                files = [{"id": row["fid"], "name": row["file_name"], "size": row["size"]} for row in rows if not row["dir"]]
                folders = [{"id": row["fid"], "name": row["file_name"]} for row in rows if row["dir"]]
                return httpx.Response(200, json={"res_code": 0, "fileListAO": {"fileList": files, "folderList": folders}})
            return quark_listing(*rows)
        if request.url.path == "/batch/createBatchTask.action":
            deleted.append(parse_qs(request.content.decode()))
            return httpx.Response(200, json={"res_code": 0, "taskId": "task"})
        if request.url.path == "/batch/checkBatchTask.action":
            return httpx.Response(200, json={"res_code": 0, "taskStatus": 4})
        assert request.url.path.endswith("/file/delete")
        deleted.append(json.loads(request.content))
        return httpx.Response(200, json={"code": 0, "status": 200})

    credentials = {"session_key": "fixture", "session_secret": "key"} if provider == "cloud189" else {"cookie": "session=fixture"}
    drive = CloudDrive(provider, "binding", credentials, transport=httpx.MockTransport(respond))
    try:
        if children == "empty":
            await drive.delete("binding", "42", "operation")
            assert len(deleted) == 1
        else:
            with pytest.raises(MediaWorkflowError):
                await drive.delete("binding", "42", "operation")
            assert deleted == []
    finally:
        await drive.close()


async def test_cloud189_batch_conflict_never_submits_conflict_resolution():
    writes = []

    def respond(request):
        if request.url.path == "/getUserInfo.action":
            return httpx.Response(200, json={"res_code": 0, "userId": "sample"})
        if request.url.path == "/listFiles.action":
            rows = [{"id": 42, "name": "Series.mkv", "size": 21}]
            return httpx.Response(200, json={"res_code": 0, "fileListAO": {"fileList": rows, "folderList": []}})
        form = parse_qs(request.content.decode())
        writes.append((request.url.path, form))
        if request.url.path == "/batch/createBatchTask.action":
            return httpx.Response(200, json={"res_code": 0, "taskId": "task"})
        assert request.url.path == "/batch/checkBatchTask.action"
        return httpx.Response(200, json={"res_code": 0, "taskStatus": 2})

    drive = CloudDrive("cloud189", "binding", {"session_key": "fixture", "session_secret": "signing-key"}, transport=httpx.MockTransport(respond))
    try:
        with pytest.raises(MediaWorkflowError) as exc:
            await drive.copy("binding", "42", "0", "operation")
        assert exc.value.code == "PATH_CONFLICT"
        assert [path for path, _ in writes] == ["/batch/createBatchTask.action", "/batch/checkBatchTask.action"]
        assert writes[0][1]["targetFolderId"] == ["-11"]
        assert json.loads(writes[0][1]["taskInfos"][0]) == [{"fileId": "42", "fileName": "Series.mkv", "isFolder": 0}]
    finally:
        await drive.close()
