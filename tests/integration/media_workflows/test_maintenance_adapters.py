import base64
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest
from PIL import Image

from integrations.media_workflows.maintenance import MaintenanceAdapter
from tests.unit.media_workflows.test_pan115_drive import drive_env

__all__ = ["drive_env"]
pytestmark = pytest.mark.asyncio


async def test_pan115_recycle_uses_six_digit_secret_and_verifies_without_replaying(drive_env):
    drive, binding, sdk, store = drive_env
    calls = []

    async def clean(payload, *, password, async_):
        calls.append((payload, password, async_))
        return {"state": True}

    async def list_bin(payload, *, async_):
        return {"state": True, "count": 0, "data": []}

    sdk.recyclebin_clean2, sdk.recyclebin_list = clean, list_bin
    record = await store.db.fetchone("SELECT * FROM mw_bindings WHERE binding_id=?", (binding,))
    target = {**dict(record), "operation": "recycle", "name": "115"}
    adapter = MaintenanceAdapter(store.db, drive, None)
    token = await adapter.dispatch(target, password="123456")
    assert token == {"accepted": True}
    assert calls == [({}, "123456", True)]
    assert await adapter.verify(target, token) == "confirmed"
    assert await adapter.verify(target, None) == "confirmed"
    assert len(calls) == 1


async def test_cloud189_recycle_polls_recorded_task_using_empty_recycle_type(media_client):
    from integrations.media_workflows.cloud_drive import CloudDrive

    seen = []
    state = [1]

    def provider(request):
        seen.append((request.method, request.url.path, parse_qs(request.content.decode())))
        if request.url.path == "/getUserInfo.action":
            return httpx.Response(200, json={"userId": "user-189"})
        if request.url.path == "/batch/createBatchTask.action":
            assert parse_qs(request.content.decode())["type"] == ["EMPTY_RECYCLE"]
            return httpx.Response(200, json={"taskId": "clear-task"})
        assert request.url.path == "/batch/checkBatchTask.action"
        assert parse_qs(request.content.decode()) == {"type": ["EMPTY_RECYCLE"], "taskId": ["clear-task"]}
        return httpx.Response(200, json={"taskStatus": state[0], "failedCount": 0})

    drive = CloudDrive("cloud189", "cloud", {"session_key": "key", "session_secret": "secret"}, transport=httpx.MockTransport(provider))
    try:
        principal = await drive.probe()
        db = media_client.runtime.db
        await db.execute(
            "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
            "VALUES('cloud','cloud189',?,'ref','verified',1)",
            (principal,),
        )
        target = {"binding_id": "cloud", "provider_id": "cloud189", "principal_digest": principal, "credential_ref": "ref", "operation": "recycle"}
        adapter = MaintenanceAdapter(db, drive, None)
        token = await adapter.dispatch(target)
        assert token == {"task_id": "clear-task"}
        assert await adapter.verify(target, token) == "pending"
        state[0] = 4
        assert await adapter.verify(target, token) == "confirmed"
        assert await adapter.verify(target, None) == "unknown"
        assert sum(path == "/batch/createBatchTask.action" for _, path, _ in seen) == 1
    finally:
        await drive.close()


async def test_real_poster_generation_uploads_composed_png_and_verifies_exact_content(media_client):
    from domain.media_workflows.models import CommandContext, JobCommand

    image = Image.new("RGB", (300, 450), (25, 150, 230))
    data = BytesIO()
    image.save(data, format="PNG")
    sample = data.getvalue()
    uploaded = []

    def emby(request):
        assert request.headers["X-Emby-Token"] == "key"
        if request.url.path == "/System/Info":
            return httpx.Response(200, json={"Id": "server"})
        if request.url.path == "/Library/MediaFolders":
            return httpx.Response(200, json={"Items": [{"Id": "movies", "Name": "Movies"}]})
        if request.url.path == "/Items":
            return httpx.Response(200, json={"Items": [{"Id": "film", "ImageTags": {"Primary": "version"}}]})
        if request.url.path == "/Items/film/Images/Primary":
            return httpx.Response(200, content=sample, headers={"Content-Type": "image/png"})
        assert request.url.path == "/Items/movies/Images/Primary"
        if request.method == "POST":
            uploaded.append(base64.b64decode(request.content))
            return httpx.Response(204)
        return httpx.Response(200, content=uploaded[-1], headers={"Content-Type": "image/png"})

    async def row(server_id):
        return {"server_id": "server", "revision": 1, "enabled": 1}

    def endpoint():
        return SimpleNamespace(url="http://emby", api_key="key")

    servers = SimpleNamespace(row=row, endpoint=endpoint)
    runtime = media_client.runtime
    context = CommandContext("admin:test", "admin_api", "test", "trace", "native:test")
    job = await runtime.jobs.create(JobCommand("maintenance.run", "posters", "posters", {}, 1, "library:default", context))
    target = {"server_id": "server", "name": "My Emby", "url": "http://emby", "revision": 1}
    async with httpx.AsyncClient(transport=httpx.MockTransport(emby)) as http:
        adapter = MaintenanceAdapter(runtime.db, None, servers, http=http)
        operations = await adapter.prepare("library_poster_refresh", [target], job_id=job.job_id)
        assert len(operations) == 1 and operations[0]["library_id"] == "movies"
        assert "key" not in str(operations)
        token = await adapter.dispatch(operations[0])
        assert await adapter.verify(operations[0], token) == "confirmed"
        with Image.open(BytesIO(uploaded[0])) as poster:
            assert poster.format == "PNG" and poster.size == (1920, 1080)
            assert poster.getpixel((100, 100)) == (25, 150, 230)
        assert len(uploaded[0]) > len(sample)
        assert await adapter.verify(operations[0], None) == "confirmed"
        assert len(uploaded) == 1


async def test_changed_115_login_identity_cannot_clear_the_replacement_account(drive_env):
    from domain.media_workflows.errors import MediaWorkflowError

    drive, binding, sdk, store = drive_env
    row = dict(await store.db.fetchone("SELECT * FROM mw_bindings WHERE binding_id=?", (binding,)))

    async def replaced(**kwargs):
        return {"state": True, "data": {"user_id": "999"}}

    async def forbidden(*args, **kwargs):
        pytest.fail("replacement account must not be cleared")

    sdk.user_my_info, sdk.recyclebin_clean2 = replaced, forbidden
    adapter = MaintenanceAdapter(store.db, drive, None)
    with pytest.raises(MediaWorkflowError) as error:
        await adapter.dispatch({**row, "operation": "recycle"}, password="123456")
    assert error.value.code == "ACCOUNT_IDENTITY_CHANGED"


async def test_115_missing_clear_response_with_remaining_bin_is_unknown(drive_env):
    drive, binding, sdk, store = drive_env

    async def listing(payload, **kwargs):
        return {"state": True, "count": 1, "data": [{"id": "remaining"}]}

    async def forbidden(*args, **kwargs):
        pytest.fail("verification must never repeat a clear operation")

    sdk.recyclebin_list, sdk.recyclebin_clean2 = listing, forbidden
    target = {**dict(await store.db.fetchone("SELECT * FROM mw_bindings WHERE binding_id=?", (binding,))), "operation": "recycle"}
    assert await MaintenanceAdapter(store.db, drive, None).verify(target, None) == "unknown"


async def test_115_auth_error_returned_after_clear_dispatch_retains_unknown_outcome(drive_env):
    from domain.media_workflows.errors import MediaWorkflowError

    drive, binding, sdk, store = drive_env
    target = {**dict(await store.db.fetchone("SELECT * FROM mw_bindings WHERE binding_id=?", (binding,))), "operation": "recycle"}

    async def expired_after_send(*args, **kwargs):
        return {"state": False, "errno": 401}

    sdk.recyclebin_clean2 = expired_after_send
    with pytest.raises(MediaWorkflowError) as error:
        await MaintenanceAdapter(store.db, drive, None).dispatch(target, password="123456")
    assert error.value.code == "OPERATION_OUTCOME_UNKNOWN"
