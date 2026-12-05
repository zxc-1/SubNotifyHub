import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.strm import PlaybackTarget
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.integration.media_workflows.test_multicloud_auto_save import URL, RemoteShare
from tests.integration.media_workflows.test_share_playback import ROOT, setup
from tests.media_workflows_support import build_test_app

pytestmark = pytest.mark.asyncio


async def body_for(runtime, binding, output):
    analysis = await runtime.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='share.analyze'")
    view = await runtime.share_workbench.get(analysis[0])
    (entry,) = (await runtime.share_workbench.files(analysis[0]))["items"]
    return {
        "analysis_id": analysis[0],
        "expected_revision": view["revision"],
        "entry_keys": [entry["entry_key"]],
        "binding_id": binding,
        "base_url": "https://media.example",
        "output_root": str(output),
    }


@pytest.mark.parametrize("foreign", [False, True])
async def test_revoke_then_reissue_same_path_preserves_foreign_bytes(tmp_path, foreign):
    async with setup(tmp_path) as (client, runtime, _, binding, old, old_url):
        path = tmp_path / "strm" / "Film.strm"
        original = path.read_bytes()
        if foreign:
            path.write_bytes(b"file supplied by media operator")
        assert (await client.delete(ROOT + "/grants/" + old["source_id"], headers={"Idempotency-Key": "revoke"})).status_code == 200
        assert (await client.head(old_url)).status_code == 403
        body = await body_for(runtime, binding, path.parent)
        reissue = await client.post(ROOT + "/grants", json=body, headers={"Idempotency-Key": "reissue"})
        if foreign:
            assert reissue.status_code == 409 and path.read_bytes() == b"file supplied by media operator", reissue.text
            active = await runtime.db.fetchone("SELECT count(*) FROM mw_share_play_sources WHERE revoked_at_ms IS NULL")
            assert active[0] == 0
        else:
            assert reissue.status_code == 201, reissue.text
            assert old["source_id"] != reissue.json()["data"]["items"][0]["source_id"] and original != path.read_bytes()
            assert (await client.head(old_url)).status_code == 403
            new = urlsplit(path.read_text().strip())
            assert (await client.head(new.path + "?" + new.query)).status_code == 302


@pytest.mark.parametrize("provider", ["quark", "uc", "cloud189"])
async def test_native_share_grant_uses_expected_binding_and_selects_managed_copy(tmp_path, provider, monkeypatch):
    path = tmp_path / "shares.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = RemoteShare(provider)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[tmp_path])

    async def unavailable(*args):
        raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "signed stream unavailable")

    monkeypatch.setattr(drive, "resolve_cloud189_share", unavailable, raising=False)
    requested = []
    direct = []

    async def manifest(*args):
        return {"share_id": "321", "entries": [{"id": "78", "parent_id": "100", "relative_path": "Movie.mkv", "size": 24, "md5": "abc"}]}

    async def fail_direct(*args):
        direct.append(args)
        await unavailable(*args)

    monkeypatch.setattr(drive, "cloud189_share_manifest", manifest, raising=False)
    monkeypatch.setattr(drive, "resolve_cloud189_share", fail_direct, raising=False)

    async def copy(origin, binding, root, payload, *, session):
        requested.append((binding, root, payload))
        return {"file_id": "copy"}, "lease"

    async def owned(*args):
        return PlaybackTarget("https://files.example.test/item", {}, None, False, False)

    monkeypatch.setattr(drive, "resolve_playback", owned)
    try:
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://app") as client:
            runtime = app.state.media_workflows
            monkeypatch.setattr(runtime.playback_copies, "get_copy", copy)
            await runtime.db.execute(
                """INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms)
                   VALUES('binding',?,'fixture','local','verified',0),('other',?,'second','local2','verified',0)""",
                (provider, provider),
            )
            response = await client.post(
                "/api/media/share-analyses",
                json={"provider": provider, "url": URL[provider], "binding_id": "binding", "password": "pass"},
                headers={"Idempotency-Key": "analysis"},
            )
            assert response.status_code == 202
            assert await runtime.runner.run_once()
            body = await body_for(runtime, "binding", tmp_path / "files")
            foreign = await client.post(ROOT + "/grants", json={**body, "binding_id": "other"}, headers={"Idempotency-Key": "wrong"})
            assert foreign.status_code == 409 and foreign.json()["error"]["code"] == "ACCOUNT_IDENTITY_CHANGED"
            grant = await client.post(ROOT + "/grants", json=body, headers={"Idempotency-Key": "issue"})
            assert grant.status_code == 201, grant.text
            assert not requested and not drive.writes
            sid = grant.json()["data"]["items"][0]["source_id"]
            params = parse_qs(urlsplit((tmp_path / "files" / "Movie.strm").read_text().strip()).query)
            target, lease = await runtime.share_playback.resolve(sid, params["grant"][0], params["token"][0], "player")
            assert target.url.endswith("/item") and lease == "lease"
            if provider == "cloud189":
                assert len(direct) == 1
                assert direct[0][2]["parent_id"] == "100" and direct[0][1]["share_id"] == "321"
            assert requested[0][:2] == ("binding", "path:/分享播放")
            received = requested[0][2]
            assert received["provider"] == provider
            assert {key: received["leaf"][key] for key in ("id", "parent_id", "name", "size", "sha1")} == {
                "id": "78",
                "parent_id": "0",
                "name": "Movie.mkv",
                "size": 24,
                "sha1": None,
            }
    finally:
        await drive.client.close()


async def test_recent_receives_list_excludes_nonplayback_and_secrets(tmp_path):
    async with setup(tmp_path) as (client, runtime, _, binding, grant, _):
        rows = [
            ("old", "share:" + grant["source_id"], "deleted", 600),
            ("other", "file:unrelated", "ready", 800),
            ("recent", "share:" + grant["source_id"], "ready", 900),
        ]
        for cid, origin, state, stamp in rows:
            await runtime.db.execute(
                """INSERT INTO mw_play_copies(copy_id,origin_key,binding_id,target_root_id,state,identity_json,touched_at_ms)
                   VALUES(?,?,?,?,?,?,?)""",
                (cid, origin, binding, "cache", state, json.dumps({"file_id": cid, "name": "Film.mkv", "size": 12}), stamp),
            )
        response = await client.get(ROOT + "/recent-receives", params={"limit": 1, "binding_id": binding})
        assert response.status_code == 200, response.text
        page = response.json()["data"]
        assert [item["copy_id"] for item in page["items"]] == ["recent"] and page["next_cursor"]
        second = await client.get(ROOT + "/recent-receives", params={"limit": 1, "binding_id": binding, "cursor": page["next_cursor"]})
        assert [item["copy_id"] for item in second.json()["data"]["items"]] == ["old"]
        assert "token" not in response.text and "secret_ref" not in response.text


async def test_revoke_blocks_old_link_even_when_output_directory_becomes_a_symlink(tmp_path):
    async with setup(tmp_path) as (client, _, _, _, grant, url):
        original = tmp_path / "strm"
        original.rename(tmp_path / "old-output")
        replacement = tmp_path / "replacement"
        replacement.mkdir()
        (replacement / "Film.strm").write_bytes(b"operator file")
        original.symlink_to(replacement, target_is_directory=True)
        result = await client.delete(ROOT + "/grants/" + grant["source_id"], headers={"Idempotency-Key": "revoke"})
        assert result.status_code == 200, result.text
        assert (await client.head(url)).status_code == 403
        assert (replacement / "Film.strm").read_bytes() == b"operator file"


async def test_reissue_by_source_rotates_capability_and_replays_without_an_analysis(tmp_path):
    async with setup(tmp_path) as (client, _, _, _, grant, original):
        endpoint = ROOT + "/grants/" + grant["source_id"] + "/reissue"
        result = await client.post(endpoint, headers={"Idempotency-Key": "reissue-source"})
        assert result.status_code == 201, result.text
        replay = await client.post(endpoint, headers={"Idempotency-Key": "reissue-source"})
        assert replay.json()["data"] == result.json()["data"]
        assert (await client.head(original)).status_code == 403
        url = urlsplit((tmp_path / "strm" / "Film.strm").read_text().strip())
        assert (await client.head(url.path + "?" + url.query)).status_code == 302
        assert "token=" not in result.text
