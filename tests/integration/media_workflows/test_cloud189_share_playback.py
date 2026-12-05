from urllib.parse import urlsplit

import httpx
import pytest

from integrations.media_workflows.cloud_drive import CloudDrive
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.integration.media_workflows.test_cloud_accounts import RapidCredentials
from tests.media_workflows_support import build_test_app

ROOT = "/api/media/share-playback/cloud189"


@pytest.mark.asyncio
async def test_cloud189_share_manifest_grant_and_get_head_without_receiving(tmp_path):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, allowed_roots=(tmp_path / "strm",))
    requests = []
    size = 2048

    def respond(req):
        requests.append((req.method, req.url.path, dict(req.url.params)))
        assert req.method in {"GET", "HEAD"}
        if req.url.path == "/getUserInfo.action":
            return httpx.Response(200, json={"res_code": 0, "userId": 64})
        if req.url.path.endswith("/getShareInfoByCodeV2.action"):
            assert req.url.params["shareCode"] == "Abcdef12"
            return httpx.Response(200, json={"fileId": "12", "shareId": 0, "isFolder": True, "shareMode": 3})
        if req.url.path.endswith("/checkAccessCode.action"):
            assert req.url.params["accessCode"] == "p4ss"
            return httpx.Response(200, json={"shareId": "456"})
        if req.url.path.endswith("/listShareDir.action"):
            assert req.url.params["shareId"] == "456" and req.url.params["accessCode"] == "p4ss"
            files = (
                [{"id": 13, "name": "Film.mkv", "size": size, "md5": "a" * 32}, {"id": 14, "name": "Film.srt", "size": 10, "md5": "b" * 32}]
                if req.url.params["pageNum"] == "1"
                else []
            )
            return httpx.Response(200, json={"fileListAO": {"count": 2, "folderList": [], "fileList": files}})
        if req.url.path == "/download/ticket":
            assert req.headers.get("SessionKey") is None and req.headers["Cookie"] == "acct=fixture"
            return httpx.Response(302, headers={"Location": "//download.189.cn/film"})
        assert req.url.path == "/open/file/getFileDownloadUrl.action" and req.headers.get("Signature")
        assert req.url.params["fileId"] == "13" and req.url.params["shareId"] == "456"
        return httpx.Response(200, json={"fileDownloadUrl": "https://cloud.189.cn/download/ticket"})

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime = app.state.media_workflows

        async def redirect(url):
            return url

        runtime.playback.http.validate_redirect = redirect
        runtime.drive.cloud_factory = lambda provider, binding, credentials: CloudDrive(provider, binding, credentials, transport=httpx.MockTransport(respond))
        runtime.drive.credentials = RapidCredentials(cloud189={"session_key": "key", "session_secret": "secret", "cookie": "acct=fixture"})
        add = await client.post("/api/media/cloud-accounts", headers={"Idempotency-Key": "account"}, json={"name": "天翼", "provider_id": "cloud189"})
        assert add.status_code == 201, add.text
        binding = add.json()["data"]["binding_id"]
        body = {"binding_id": binding, "url": "https://cloud.189.cn/t/Abcdef12", "password": "p4ss"}
        response = await client.post(ROOT + "/manifest", json=body)
        assert response.status_code == 200, response.text
        manifest = response.json()["data"]
        assert manifest["entries"][0]["id"] == "13" and "p4ss" not in response.text
        grant_request = {
            **body,
            "manifest_digest": manifest["manifest_digest"],
            "file_ids": ["13", "14"],
            "base_url": "https://media.example",
            "output_root": str(tmp_path / "strm"),
        }
        create = await client.post(ROOT + "/grants", headers={"Idempotency-Key": "grant"}, json=grant_request)
        assert create.status_code == 201, create.text
        assert "p4ss" not in create.text and len(create.json()["data"]["items"]) == 1
        subtitle = await client.post(ROOT + "/grants", headers={"Idempotency-Key": "subtitle"}, json={**grant_request, "file_ids": ["14"]})
        assert subtitle.status_code == 422, subtitle.text
        url = urlsplit((tmp_path / "strm" / "Film.strm").read_text().strip())
        for method in ("HEAD", "GET"):
            play = await client.request(method, url.path + "?" + url.query, headers={"User-Agent": "player"})
            assert play.status_code == 302, play.text
            assert play.headers["Location"] == "https://download.189.cn/film"
        size += 1
        stale = await client.post(ROOT + "/grants", headers={"Idempotency-Key": "changed"}, json=grant_request)
        assert stale.status_code == 409, stale.text
        assert (await client.head(url.path + "?" + url.query)).status_code != 302
        assert len([req for req in requests if req[1] == "/open/file/getFileDownloadUrl.action"]) == 2


@pytest.mark.asyncio
async def test_manifest_rejects_directory_truncated_before_reported_count():
    from domain.media_workflows.errors import MediaWorkflowError

    def respond(req):
        if req.url.path.endswith("/getShareInfoByCodeV2.action"):
            return httpx.Response(200, json={"fileId": 12, "shareId": 45, "isFolder": True, "shareMode": 3})
        files = [{"id": 13, "name": "one.mkv", "size": 4}] if req.url.params["pageNum"] == "1" else []
        return httpx.Response(200, json={"fileListAO": {"count": 2, "fileList": files}})

    drive = CloudDrive("cloud189", "account", {"session_key": "key", "session_secret": "secret"}, transport=httpx.MockTransport(respond))
    try:
        with pytest.raises(MediaWorkflowError, match="分页"):
            await drive.cloud189_share_manifest("account", {"share_code": "Abcdef12", "password": ""})
    finally:
        await drive.close()


@pytest.mark.asyncio
async def test_single_file_share_validates_its_own_root_identity():
    from domain.media_workflows.errors import MediaWorkflowError

    calls = []

    def respond(req):
        calls.append(req.url.path)
        return httpx.Response(200, json={"fileId": 13, "fileName": "file.mkv", "fileSize": 4, "shareId": 45, "isFolder": False, "shareMode": 3})

    drive = CloudDrive("cloud189", "account", {"session_key": "key", "session_secret": "secret"}, transport=httpx.MockTransport(respond))
    try:
        source = {"share_code": "Abcdef12", "password": ""}
        manifest = await drive.cloud189_share_manifest("account", source)
        (leaf,) = manifest["entries"]
        assert leaf["id"] == "13" and leaf["size"] == 4
        with pytest.raises(MediaWorkflowError) as changed:
            await drive.resolve_cloud189_share("account", {**source, "share_id": "46"}, leaf, "agent")
        assert changed.value.code == "PLAN_STALE" and len(calls) == 2
    finally:
        await drive.close()
