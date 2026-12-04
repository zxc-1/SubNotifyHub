import json
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.cloud_drive import CloudDrive
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.integration.media_workflows.test_automations import advance, request, run
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app

pytestmark = pytest.mark.asyncio
URL = {"quark": "https://pan.quark.cn/s/share1234", "uc": "https://drive.uc.cn/s/share1234", "cloud189": "https://cloud.189.cn/t/share1234"}


class RemoteShare(FakeDrive):
    def __init__(self, provider):
        super().__init__()
        self.provider = provider
        self.writes = []
        self.hidden = None
        self.lose = True
        self.truncate = False
        credentials = {"session_key": "test", "session_secret": "test"} if provider == "cloud189" else {"cookie": "session=fixture"}
        self.client = CloudDrive(provider, "binding", credentials, transport=httpx.MockTransport(self.http))

    def http(self, request):
        path = request.url.path
        cloud189 = self.provider == "cloud189"
        if path == "/account/info":
            return httpx.Response(200, json={"success": True, "data": {"user_id": "account"}})
        if path == "/getUserInfo.action":
            return httpx.Response(200, json={"res_code": 0, "userId": "account"})
        if path.endswith("/getShareInfoByCodeV2.action"):
            return httpx.Response(200, json={"res_code": 0, "shareId": "123", "shareMode": 1, "fileId": "70", "isFolder": True})
        if path.endswith("/checkAccessCode.action"):
            assert request.url.params["accessCode"] == "pass"
            return httpx.Response(200, json={"res_code": 0, "shareId": "123"})
        if path.endswith("/listShareDir.action"):
            assert request.url.params["fileId"] == "70" and request.url.params["shareId"] == "123"
            rows = [{"id": 78, "name": "Movie.mkv", "size": 24}] if request.url.params["pageNum"] == "1" else []
            return httpx.Response(200, json={"res_code": 0, "fileListAO": {"count": 2 if self.truncate else 1, "fileList": rows, "folderList": []}})
        if path.endswith("/share/sharepage/token"):
            assert json.loads(request.content)["passcode"] == "pass"
            return httpx.Response(200, json={"code": 0, "status": 200, "data": {"stoken": "session-token"}})
        if path.endswith("/share/sharepage/detail"):
            assert request.url.params["pdir_fid"] == "0" and request.url.params["pwd_id"] == "share1234"
            rows = [{"fid": "78", "pdir_fid": "0", "file_name": "Movie.mkv", "size": 24, "dir": False, "share_fid_token": "leaf-token"}]
            return httpx.Response(200, json={"code": 0, "status": 200, "data": {"list": rows}, "metadata": {"_total": 2 if self.truncate else 1}})
        if path.endswith("/batch/checkBatchTask.action"):
            assert parse_qs(request.content.decode()) == {"type": ["SHARE_SAVE"], "taskId": ["task"]}
            return httpx.Response(200, json={"res_code": 0, "taskStatus": 4})
        if path.endswith("/task"):
            assert request.url.params["task_id"] == "task"
            return httpx.Response(200, json={"code": 0, "status": 200, "data": {"save_as": {"save_as_top_fids": ["900"], "to_pdir_fid": self.writes[-1]}}})
        if cloud189:
            assert path == "/batch/createBatchTask.action" and request.headers["SessionKey"] == "test"
            data = parse_qs(request.content.decode())
            assert data["type"] == ["SHARE_SAVE"] and data["shareId"] == ["123"]
            assert json.loads(data["taskInfos"][0]) == [{"fileId": "78", "fileName": "Movie.mkv", "isFolder": 0}]
            target = data["targetFolderId"][0]
        else:
            assert path.endswith("/share/sharepage/save")
            data = json.loads(request.content)
            assert data["fid_list"] == ["78"] and data["fid_token_list"] == ["leaf-token"] and data["stoken"] == "session-token"
            target = data["to_pdir_fid"]
        assert target != "0"
        self.writes.append(target)
        self.add(CloudEntry("binding", "900", target, "Movie.mkv", False, 24, None, None, None))
        self.hidden = target
        if self.lose:
            raise httpx.ReadTimeout("lost after accepted", request=request)
        return httpx.Response(200, json={"res_code": 0, "taskId": "task"} if cloud189 else {"code": 0, "status": 200, "data": {"task_id": "task"}})

    async def automation_share_page(self, binding, credential, parent, cursor):
        from integrations.media_workflows.automation_share import AutoSaveShare

        return await AutoSaveShare(self.client).automation_share_page(binding, credential, parent, cursor)

    async def automation_receive(self, binding, credential, source_id, source_parent, parent):
        from integrations.media_workflows.automation_share import AutoSaveShare

        return await AutoSaveShare(self.client).automation_receive(binding, credential, source_id, source_parent, parent)

    async def list_page(self, binding_id, parent_id, cursor, page_size):
        if self.lose and self.hidden == parent_id:
            raise MediaWorkflowError("UPSTREAM_ERROR", "receipt hidden")
        return await super().list_page(binding_id, parent_id, cursor, page_size)


@pytest.mark.parametrize("provider", list(URL))
async def test_same_provider_auto_save_reopens_lost_write_once_and_remembers_file(tmp_path, provider):
    path = tmp_path / "automatic.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = RemoteShare(provider)
    now = [0]
    ids = SimpleNamespace()
    try:
        for phase in ("submit", "reopen"):
            app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
            async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://app") as client:
                runtime = app.state.media_workflows
                now[0] = now[0] or runtime.jobs.clock()
                runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
                if phase == "submit":
                    await runtime.db.execute(
                        """INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms)
                           VALUES('binding',?,'fixture','test','verified',0)""",
                        (provider,),
                    )
                    body = {"name": "Copy", "kind": "auto_save", "url": URL[provider], "password": "pass", "target": {"binding_id": "binding", "root_id": "0"}}
                    ids.task = await request(client, "POST", "", body, "new", 201)
                    ids.job = await run(client, ids.task, "start")
                    for _ in range(100):
                        if await runtime.db.fetchone("SELECT 1 FROM mw_operation_receipts WHERE kind='share.receive' AND state='unknown'"):
                            break
                        if not await runtime.run_once(now[0]):
                            now[0] += 1000
                    else:
                        pytest.fail(str(await runtime.jobs.get(ids.job)))
                    assert len(drive.writes) == 1
                else:
                    drive.lose = False
                    now[0] += 60000
                    completed = await advance(runtime, now, ids.job)
                    assert completed["state"] == "succeeded", completed
                    assert completed["result"]["counts"]["saved_files"] == 1
                    repeat = await advance(runtime, now, await run(client, ids.task, "again"))
                    assert repeat["result"]["counts"]["saved_files"] == 0
                    assert drive.entries["binding", "900"].parent_id == "0" and len(drive.writes) == 1
    finally:
        await drive.client.close()


@pytest.mark.parametrize("provider", list(URL))
async def test_share_adapter_requires_complete_pages_and_account_scoped_receipt(provider):
    from domain.media_workflows.share_links import account_share_credential

    drive = RemoteShare(provider)
    drive.lose = False
    credential = {**account_share_credential(URL[provider], "pass"), "binding_id": "binding"}
    try:
        drive.truncate = True
        with pytest.raises(MediaWorkflowError) as incomplete:
            await drive.automation_share_page("binding", credential, "0", None)
        assert incomplete.value.code == "SCAN_INCOMPLETE"
        assert not drive.writes
        drive.truncate = False
        with pytest.raises(MediaWorkflowError) as foreign:
            await drive.automation_receive("other", credential, "78", "0", "74")
        assert foreign.value.code == "ACCOUNT_IDENTITY_CHANGED"
        assert not drive.writes
        await drive.automation_receive("binding", credential, "78", "0", "74")
        assert drive.writes == ["74"]
    finally:
        await drive.client.close()


@pytest.mark.parametrize("provider", list(URL))
async def test_share_workbench_and_bot_admit_a_bound_native_source(tmp_path, provider, monkeypatch):
    from tg_bot.app.dispatch_message import _parsed_to_legacy_dict, parse_incoming_message
    from tg_bot.features.share import bot_organization

    path = tmp_path / "native-source.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = RemoteShare(provider)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    try:
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://app") as client:
            runtime = app.state.media_workflows
            await runtime.db.execute(
                """INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms)
                   VALUES('binding',?,'fixture','account','verified',0), ('other',?,'other','account2','verified',0)""",
                (provider, provider),
            )
            root = "/api/media/share-analyses"
            body = {"url": URL[provider], "provider": provider, "password": "pass", "binding_id": "binding"}
            response = await client.post(root, json=body, headers={"Idempotency-Key": "analyze"})
            assert response.status_code == 202, response.text
            analysis = response.json()["data"]["job_id"]
            assert await runtime.runner.run_once()
            view = (await client.get(root + "/" + analysis)).json()["data"]
            assert view["complete"], view
            page = (await client.get(root + "/" + analysis + "/files")).json()["data"]
            entry = page["items"][0]
            receive = {"expected_revision": view["revision"], "selection": {"entry_keys": [entry["entry_key"]]}, "binding_id": "other", "target_root_id": "0"}
            response = await client.post(root + "/" + analysis + "/receive-plans", json=receive, headers={"Idempotency-Key": "wrong"})
            assert response.status_code == 409, response.text
            assert response.json()["error"]["code"] == "ACCOUNT_IDENTITY_CHANGED"
            async with runtime.db.transaction() as tx:
                await runtime.config.update_in(tx, 1, {"bot_organization": {"enabled": True, "target": {"binding_id": "binding", "root_id": "0"}}}, "tester")
            monkeypatch.setattr(bot_organization, "native_selected", lambda: True)
            monkeypatch.setattr(bot_organization, "get_native_subscription_backend", lambda: SimpleNamespace(bot_organization=runtime.bot_organization))
            text = URL[provider] + ("?accessCode=pass" if provider == "cloud189" else "?pwd=pass")
            parsed = _parsed_to_legacy_dict(parse_incoming_message(text))
            assert await bot_organization.admit_message(parsed, chat_id=123, user_id=1, message_id=11, update_id="17")
            job = await runtime.db.fetchone("SELECT input_json FROM mw_jobs WHERE kind='bot.organization'")
            assert job and "pass" not in job[0]
    finally:
        await drive.client.close()
