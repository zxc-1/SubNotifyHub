from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx
import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from domain.media_workflows.models import PlaybackTarget
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app

pytestmark = pytest.mark.asyncio
ROOT = "/api/media/share-playback"


class Drive(FakeDrive):
    def __init__(self):
        super().__init__()
        self.direct = True
        self.received = []

    async def resolve_share_playback(self, binding_id, credential, file_id, user_agent):
        assert credential["share_code"] == "fixture" and file_id == "101"
        if not self.direct:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "requires a managed copy")
        return PlaybackTarget("https://files.115.com/direct", {}, None, False, False)

    async def receive_share_file(self, binding_id, code, password, file_id, parent_id):
        self.received.append(file_id)
        self.add(CloudEntry(binding_id, self._new_id(binding_id), parent_id, "Film.mkv", False, 12, "a" * 40, None, None))

    async def resolve_playback(self, binding, file_id, user_agent):
        return PlaybackTarget("https://files.115.com/owned", {}, None, False, False)

    async def delete(self, binding, file_id, operation_key):
        assert file_id != "0"
        self.entries.pop((binding, file_id))


@asynccontextmanager
async def setup(tmp_path):
    path = tmp_path / "test.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = Drive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=(tmp_path / "strm",))
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "principal", "fixture")).binding_id
        drive.add(CloudEntry(binding, "cache", "0", "Cache", True, 0, None, None, None))

        async def page(credential, parent, cursor):
            assert parent == "0" and cursor is None
            return [{"id": "101", "name": "Film.mkv", "is_dir": False, "size": 12, "sha1": "a" * 40}], None, True

        async def redirect(url):
            return url

        runtime.share_workbench.sources.page = page
        runtime.playback.http.validate_redirect = redirect
        result = await client.post(
            "/api/media/share-analyses", headers={"Idempotency-Key": "analysis"}, json={"url": "https://115.com/s/fixture", "password": "fixture-only"}
        )
        analysis = result.json()["data"]["job_id"]
        assert await runtime.run_once(runtime.jobs.clock())
        snapshot = await runtime.share_workbench.get(analysis)
        entry = (await runtime.share_workbench.files(analysis))["items"][0]["entry_key"]
        body = {
            "analysis_id": analysis,
            "expected_revision": snapshot["revision"],
            "entry_keys": [entry],
            "binding_id": binding,
            "target_root_id": "cache",
            "base_url": "https://media.example",
            "output_root": str(tmp_path / "strm"),
        }
        result = await client.post(ROOT + "/grants", headers={"Idempotency-Key": "grant"}, json=body)
        assert result.status_code == 201, result.text
        (grant,) = result.json()["data"]["items"]
        assert "fixture-only" not in result.text and "token=" not in result.text
        assert not drive.received
        url = urlsplit((tmp_path / "strm" / "Film.strm").read_text().strip())
        yield client, runtime, drive, binding, grant, url.path + "?" + url.query


async def test_share_strm_is_revocable_and_does_not_receive_on_direct_play(tmp_path):
    async with setup(tmp_path) as (client, runtime, drive, binding, grant, url):
        assert (await client.get(url.split("?")[0])).status_code == 403
        for method in ("HEAD", "GET"):
            response = await client.request(method, url, headers={"Range": "bytes=0-1"})
            assert response.status_code == 302 and response.headers["location"].endswith("direct")
        assert not drive.received
        response = await client.delete(ROOT + "/grants/" + grant["source_id"], headers={"Idempotency-Key": "revoke"})
        assert response.status_code == 200
        assert (await client.head(url)).status_code == 403


async def test_missing_direct_link_queues_a_single_managed_receive_and_cleanup_preserves_foreign_files(tmp_path):
    async with setup(tmp_path) as (client, runtime, drive, binding, grant, url):
        drive.direct = False
        drive.add(CloudEntry(binding, "manual", "cache", "Film.mkv", False, 12, "a" * 40, None, None))
        # No background workers in this fixture. The same materialization resumes through the normal queue.
        for _ in range(2):
            assert (await client.head(url)).status_code == 503
        assert await runtime.run_once(runtime.jobs.clock())
        assert drive.received == ["101"]

        async def upstream(req):
            assert req.url.path == "/owned"
            return httpx.Response(206, stream=httpx.ByteStream(b"ab"), headers={"Content-Range": "bytes 0-1/12"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as remote:
            from integrations.media_workflows.playback_http import PlaybackHttp

            runtime.playback.http = PlaybackHttp(client=remote)
            response = await client.get(url, headers={"Range": "bytes=0-1"})
        assert (response.status_code, response.content) == (206, b"ab")
        assert (await runtime.db.fetchone("SELECT COUNT(*) FROM mw_play_leases"))[0] == 0
        for key, offset in (("active", 0), ("expired", 9 * 86400_000)):
            now = runtime.jobs.clock() + offset
            runtime.jobs.clock = lambda now=now: now
            runtime.runner._clock = lambda now=now: now
            result = await client.post(ROOT + "/cleanup", headers={"Idempotency-Key": key})
            assert result.status_code == 202
            assert await runtime.run_once(now)
            job = await runtime.jobs.get(result.json()["data"]["job_id"])
            assert job["state"] == "succeeded", job
            assert job["result"]["removed"] == int(bool(offset))
        assert (await drive.stat(binding, "manual")).name == "Film.mkv"


async def test_owned_simultaneous_playback_copies_for_another_device_only(tmp_path):
    async with setup(tmp_path) as (_, runtime, drive, binding, _, _):
        source = CloudEntry(binding, "owned", "0", "Library.mkv", False, 16, "b" * 40, None, None)
        drive.add(source)
        copies = runtime.playback_copies
        first, lease = await copies.owned_file(source, "user", "first", root="cache", limit=3)
        assert first == "owned" and lease
        assert (await copies.owned_file(source, "user", "first", root="cache", limit=3))[0] == "owned"
        with pytest.raises(MediaWorkflowError, match="副本"):
            await copies.owned_file(source, "user", "second", root="cache", limit=2)
        with pytest.raises(MediaWorkflowError) as denied:
            await copies.owned_file(source, "user", "third", root="cache", limit=2)
        assert denied.value.code == "PLAYBACK_LIMIT_REACHED"
        assert await runtime.run_once(runtime.jobs.clock())
        other, lease = await copies.owned_file(source, "user", "second", root="cache", limit=3)
        assert other != "owned" and lease
        assert len([call for call in drive.calls if call[0] == "copy"]) == 1
        assert (await copies.owned_file(source, "user", "second", root="cache", limit=3))[0] == other
        async with copies.stream_lease(lease):
            assert (await runtime.db.fetchone("SELECT expires_at_ms FROM mw_play_leases WHERE lease_id=?", (lease,)))[0] > runtime.jobs.clock()


async def test_cleanup_recovers_lost_folder_delete_ack_and_keeps_a_durable_receipt(tmp_path):
    async with setup(tmp_path) as (client, runtime, drive, binding, _, url):
        drive.direct = False
        assert (await client.head(url)).status_code == 503
        assert await runtime.run_once(runtime.jobs.clock())
        now = runtime.jobs.clock() + 9 * 86400_000
        runtime.jobs.clock = runtime.runner._clock = lambda: now
        deleted = []
        delete = drive.delete

        async def lost(binding, file_id, key):
            folder = (await drive.stat(binding, file_id)).is_dir
            await delete(binding, file_id, key)
            if folder:
                deleted.append(file_id)
                raise OSError("lost response")

        drive.delete = lost
        queued = await client.post(ROOT + "/cleanup", headers={"Idempotency-Key": "lost-stage-reply"})
        assert await runtime.run_once(now)
        job = await runtime.jobs.get(queued.json()["data"]["job_id"])
        assert job["state"] == "succeeded", job["error"]
        assert len(deleted) == 1
        receipts = await runtime.db.fetchall("SELECT kind,state FROM mw_operation_receipts WHERE job_id=? ORDER BY kind", (job["job_id"],))
        assert [tuple(row) for row in receipts] == [("playback.delete", "confirmed"), ("playback.delete_stage", "confirmed")]


async def test_cleanup_preserves_a_long_stream_beyond_original_lease(tmp_path, monkeypatch):
    import asyncio

    from services.media_workflows.strm import play_copies

    async with setup(tmp_path) as (client, runtime, drive, binding, grant, url):
        drive.direct = False
        assert (await client.head(url)).status_code == 503
        assert await runtime.run_once(runtime.jobs.clock())
        copies = runtime.playback_copies
        now = [runtime.jobs.clock()]
        runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
        monkeypatch.setattr(play_copies, "_LEASE", 150)
        entry, lease = await copies.get_copy("share:" + grant["source_id"], binding, "cache", {}, session="player")
        async with copies.stream_lease(lease):
            now[0] += 9 * 86400_000
            async with asyncio.timeout(2):
                while (await runtime.db.fetchone("SELECT expires_at_ms FROM mw_play_leases WHERE lease_id=?", (lease,)))[0] <= now[0]:
                    await asyncio.sleep(0.01)
            queued = await client.post(ROOT + "/cleanup", headers={"Idempotency-Key": "while-streaming"})
            assert await runtime.run_once(now[0])
            assert (await runtime.jobs.get(queued.json()["data"]["job_id"]))["result"]["removed"] == 0
            assert (await drive.stat(binding, entry["file_id"])).file_id == entry["file_id"]
        assert not await runtime.db.fetchone("SELECT 1 FROM mw_play_leases WHERE lease_id=?", (lease,))


async def test_cancel_before_receive_can_play_again_without_reusing_a_dead_job(tmp_path):
    async with setup(tmp_path) as (client, runtime, drive, _, _, url):
        drive.direct = False
        assert (await client.head(url)).status_code == 503
        old = await runtime.db.fetchone("SELECT copy_id,job_id FROM mw_play_copies")
        job = await runtime.jobs.get(old["job_id"])
        await runtime.jobs.cancel(job["job_id"], job["revision"])
        assert (await client.head(url)).status_code == 503
        active = await runtime.db.fetchone("SELECT job_id FROM mw_play_copies WHERE state='pending'")
        assert active[0] != old["job_id"]
        assert await runtime.run_once(runtime.jobs.clock())
        assert drive.received == ["101"]


async def test_cleanup_keeps_ownership_when_stat_and_listing_disagree(tmp_path):
    async with setup(tmp_path) as (client, runtime, drive, binding, _, url):
        drive.direct = False
        assert (await client.head(url)).status_code == 503
        assert await runtime.run_once(runtime.jobs.clock())
        now = runtime.jobs.clock() + 9 * 86400_000
        runtime.jobs.clock = runtime.runner._clock = lambda: now
        hidden = set()
        stat = drive.stat

        async def not_deleted(binding, file_id, key):
            hidden.add(file_id)
            raise OSError("no response")

        async def lagging(binding, file_id):
            if file_id in hidden:
                hidden.remove(file_id)
                raise MediaWorkflowError("NOT_FOUND", "stat not visible yet")
            return await stat(binding, file_id)

        drive.delete, drive.stat = not_deleted, lagging
        queued = await client.post(ROOT + "/cleanup", headers={"Idempotency-Key": "inconsistent-delete"})
        assert await runtime.run_once(now)
        job = await runtime.jobs.get(queued.json()["data"]["job_id"])
        assert job["state"] in {"waiting_review", "reconciling"}
        assert (await runtime.db.fetchone("SELECT state FROM mw_play_copies"))[0] == "deleting"
        assert (await runtime.db.fetchone("SELECT state FROM mw_operation_receipts WHERE kind='playback.delete'"))[0] == "unknown"


@pytest.mark.parametrize("provider", ["quark", "uc", "cloud189"])
async def test_provider_materializes_its_own_share_once_and_recovers_hidden_receipt(tmp_path, provider):
    import json

    from domain.media_workflows.share_links import account_share_credential
    from tests.integration.media_workflows.test_multicloud_auto_save import URL, RemoteShare

    path = tmp_path / "copy.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = RemoteShare(provider)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    try:
        async with app.router.lifespan_context(app):
            runtime = app.state.media_workflows
            now = runtime.jobs.clock()
            runtime.jobs.clock = runtime.runner._clock = lambda: now
            leaf = {"id": "78", "name": "Movie.mkv", "parent_id": "0", "entry_key": "test-key", "size": 24, "sha1": None}
            async with runtime.db.transaction() as tx:
                await tx.execute("INSERT INTO mw_bindings VALUES('binding',?,'fixture','account',1,'verified',1,1)", (provider,))
                cred = {**account_share_credential(URL[provider], "pass"), "binding_id": "binding"}
                secret = await runtime.secrets.put(cred, purpose="share_access", owner_ref="library:default", created_at_ms=now, tx=tx)
                token_ref = await runtime.secrets.put({"token": "stub"}, purpose="playback_grant", owner_ref="sid", created_at_ms=now, tx=tx)
                await tx.execute(
                    "INSERT INTO mw_share_play_sources VALUES('sid','binding','0',?,?,'gid','digest',?,'https://player.test','/unused','sample','key',1,NULL)",
                    (secret, json.dumps(leaf), token_ref),
                )
            args = ("share:sid", "binding", "0", {"source_id": "sid", "provider": provider, "leaf": leaf, "share_secret_ref": secret})
            with pytest.raises(MediaWorkflowError):
                await runtime.playback_copies.get_copy(*args, session="device")
            assert await runtime.run_once(now)
            assert len(drive.writes) == 1
            drive.lose = False
            await runtime.stop()
            await runtime.start()
            now += 120_000
            runtime.jobs.clock = runtime.runner._clock = lambda: now
            for _ in range(4):
                await runtime.run_once(now)
            entry, lease = await runtime.playback_copies.get_copy(*args, session="device")
            assert entry["file_id"] == "900" and lease and len(drive.writes) == 1
    finally:
        await drive.client.close()
