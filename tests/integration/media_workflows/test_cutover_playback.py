"""Adopted legacy STRM paths play through the mounted native app, survive repairs, and roll back to their original bytes."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
import pytest

from crawler import public_host_guard
from domain.media_workflows.models import CloudEntry, PlaybackTarget
from integrations.media_workflows.playback_http import PlaybackHttp
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.integration.media_workflows.test_cutover import _replace_with_same_bytes
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app


async def _resolve_files_host(host, port):
    assert host == "files.115.com"
    return ["8.8.8.8"]


class _LegacyLibrary:
    """Two MediaHelp STRM files in an Emby library folder, the fake drive behind them, and the media upstream serves."""

    def __init__(self, tmp_path):
        self.output = tmp_path / "emby-library"
        self.db_path = tmp_path / "runtime.db"
        self.legacy = {
            "Movies/Film.strm": ("101", "https://old.example/videoPlayUrl?fullid=101&oldPc=first&oldAcct=team\r\n"),
            "Movies/Film Team.strm": ("102", "https://old.example/stream?fullid=102&oldPc=second&oldAcct=team\n"),
        }
        self.before = {relative: url.encode() for relative, (_, url) in self.legacy.items()}
        self.drive = FakeDrive()
        self.upstream_calls = []
        self.media = {"101": b"film", "102": b"disc"}

    @classmethod
    async def create(cls, tmp_path, monkeypatch):
        library = cls(tmp_path)
        (library.output / "Movies").mkdir(parents=True)
        for relative, content in library.before.items():
            (library.output / relative).write_bytes(content)
        await apply_migrations(library.db_path)
        MediaSecretVault.initialize(library.db_path)
        monkeypatch.setattr(public_host_guard, "resolve_host", _resolve_files_host)
        return library

    def upstream(self, request):
        file_id = request.url.path.rsplit("/", 1)[-1]
        content = self.media[file_id]
        byte_range = request.headers.get("range")
        self.upstream_calls.append((file_id, request.method, byte_range))
        headers = {"Content-Type": "video/mp4", "Content-Length": str(len(content)), "Accept-Ranges": "bytes"}
        if byte_range == "bytes=1-2":
            headers.update({"Content-Range": f"bytes 1-2/{len(content)}", "Content-Length": "2"})
            return httpx.Response(206, headers=headers, stream=httpx.ByteStream(content[1:3]))
        return httpx.Response(200, headers=headers, stream=httpx.ByteStream(b"" if request.method == "HEAD" else content))

    @asynccontextmanager
    async def session(self):
        app = build_test_app(self.db_path, enabled=True, drive_factory=lambda _: self.drive, allowed_roots=[self.output])
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://native.test") as client,
            httpx.AsyncClient(transport=public_host_guard.PublicHostTransport(httpx.MockTransport(self.upstream))) as fake_upstream,
        ):
            runtime = app.state.media_workflows
            await runtime.playback.http.close()
            runtime.playback.http = PlaybackHttp(client=fake_upstream)
            yield client, runtime


async def _get(client, route):
    response = await client.get(f"/api/media{route}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _run(client, runtime, route, key, payload):
    response = await client.post(f"/api/media{route}", headers={"Idempotency-Key": key}, json=payload)
    assert response.status_code == 202, response.text
    assert await runtime.run_once(runtime.jobs.clock())
    job = await _get(client, f"/jobs/{response.json()['data']['job_id']}")
    assert job["state"] == "succeeded", job
    return job["result"]


async def _execute(client, runtime, plan_id, key):
    preview = await _get(client, f"/plans/{plan_id}")
    return await _run(client, runtime, f"/plans/{plan_id}/execute", key, {"expected_revision": preview["revision"], "digest": preview["digest"]})


async def _adopt_legacy_strm(library, monkeypatch):
    """Import the legacy library, reject an expired adoption plan, then adopt both STRM files onto native links."""
    output, legacy, drive = library.output, library.legacy, library.drive
    async with library.session() as (client, runtime):
        binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
        drive.add(CloudEntry(binding, "50", "0", "Movies", True, 0, None, None, None))
        for file_id, pickcode, filename in (("101", "first", "Film.mkv"), ("102", "second", "Film.mp4")):
            drive.add(CloudEntry(binding, file_id, "50", filename, False, 4, None, pickcode, None))
            drive.playback[binding, file_id] = PlaybackTarget(f"https://files.115.com/video/{file_id}", {"User-Agent": "BoundFixture"}, None, False, True)
        preview = await _run(
            client,
            runtime,
            "/imports/mediahelp/preview",
            "import-preview",
            {
                "source_instance_id": "old-test",
                "binding_mapping": {"team": binding},
                "native_base_url": "https://native.test",
                "strm_profiles": [{"id": "old-movies", "cloud_account_id": "team", "root_id": "50", "output_root": str(output)}],
                "legacy_playback": {
                    "base_url": "https://old.example",
                    "account_id": "team",
                    "query_parameters": {"file_id": "fullid", "pickcode": "oldPc", "account": "oldAcct"},
                },
                "legacy_artifacts": [{"relative_path": relative, "binding_id": binding, "file_id": file_id} for relative, (file_id, _) in legacy.items()],
            },
        )
        import_id = preview["import_id"]
        frozen = await _get(client, f"/imports/{import_id}")
        committed = await _run(
            client,
            runtime,
            f"/imports/{import_id}/commit",
            "import-commit",
            {
                "expected_revision": frozen["revision"],
                "digest": frozen["digest"],
            },
        )
        profile_id = committed["mappings"][0]["local_id"]
        inputs = {"expected_revision": frozen["revision"], "profile_id": profile_id, "relative_paths": list(legacy)}
        expired_id = (await _run(client, runtime, f"/imports/{import_id}/strm-plans", "expired-preview", {**inputs, "direction": "adopt"}))["plan_id"]
        expired = await runtime.plans.get(expired_id)
        with monkeypatch.context() as clock:
            clock.setattr(runtime.jobs, "clock", lambda: expired["expires_at_ms"])
            rejected = await client.post(
                f"/api/media/plans/{expired_id}/execute",
                headers={"Idempotency-Key": "expired-adoption"},
                json={"expected_revision": expired["revision"], "digest": expired["digest"]},
            )
        assert rejected.status_code == 409 and rejected.json()["error"]["code"] == "PLAN_STALE"
        assert (await runtime.plans.get(expired_id))["execution_job_id"] is None
        plan_id = (await _run(client, runtime, f"/imports/{import_id}/strm-plans", "adopt-preview", {**inputs, "direction": "adopt"}))["plan_id"]
        assert {relative: (output / relative).read_bytes() for relative in legacy} == library.before
        await _execute(client, runtime, plan_id, "adopt-execute")
        links = {relative: (output / relative).read_text().strip() for relative in legacy}
        assert all(urlsplit(url).hostname == "native.test" for url in links.values())
        assert {path.relative_to(output).as_posix() for path in output.rglob("*.strm")} == set(legacy)
    return SimpleNamespace(import_id=import_id, profile_id=profile_id, inputs=inputs, plan_id=plan_id, links=links)


async def _changed_base_url_makes_rollback_stale(library, adopted):
    """Repairs after the profile's base URL changes and changes back leave every adopted file stale for rollback."""
    output, profile_id = library.output, adopted.profile_id
    async with library.session() as (client, runtime):
        relative = next(iter(library.legacy))
        original = (output / relative).read_bytes()
        profile = await _get(client, f"/strm-profiles/{profile_id}")
        target = output / relative
        for attempt, base_url in enumerate(("https://other.test", profile["base_url"])):
            response = await client.patch(
                f"/api/media/strm-profiles/{profile_id}",
                headers={"Idempotency-Key": f"change-url-{attempt}"},
                json={"expected_revision": profile["revision"], "base_url": base_url},
            )
            assert response.status_code == 200, response.text
            profile = response.json()["data"]
            target.unlink()
            await _run(
                client,
                runtime,
                f"/strm-profiles/{profile_id}/runs",
                f"repair-{attempt}",
                {"expected_revision": profile["revision"], "mode": "repair"},
            )
            assert (target.read_bytes() == original) == (attempt == 1)
        changed = await _run(
            client,
            runtime,
            f"/imports/{adopted.import_id}/strm-plans",
            "rollback-changed-content",
            {**adopted.inputs, "direction": "rollback", "original_plan_id": adopted.plan_id},
        )
        conflicts = (await _get(client, f"/plans/{changed['plan_id']}"))["conflicts"]
        assert conflicts == [{"relative_path": path, "code": "PLAN_STALE"} for path in sorted(library.legacy)]


async def _repairs_restore_bytes_and_rollback_checks_edits(library, adopted):
    """Repairs rewrite a deleted STRM with its exact bytes; rollback flags a user edit as stale and a same-bytes replacement as a conflict."""
    output, profile_id = library.output, adopted.profile_id
    async with library.session() as (client, runtime):
        relative = next(iter(library.legacy))
        original = (output / relative).read_bytes()
        profile = await _get(client, f"/strm-profiles/{profile_id}")
        for attempt in range(2):
            (output / relative).unlink()
            restored = await _run(
                client,
                runtime,
                f"/strm-profiles/{profile_id}/runs",
                f"repair-{attempt}",
                {"expected_revision": profile["revision"], "mode": "repair"},
            )
            assert restored["changed"] == 1
            assert (output / relative).read_bytes() == original

        target = output / relative
        undo = {**adopted.inputs, "direction": "rollback", "original_plan_id": adopted.plan_id}
        target.write_bytes(b"https://external.test/user-edit\n")
        edited = await _run(client, runtime, f"/imports/{adopted.import_id}/strm-plans", "rollback-edited", undo)
        assert (await _get(client, f"/plans/{edited['plan_id']}"))["conflicts"] == [{"relative_path": relative, "code": "PLAN_STALE"}]
        target.write_bytes(original)
        parked = _replace_with_same_bytes(target)
        foreign = await _run(client, runtime, f"/imports/{adopted.import_id}/strm-plans", "rollback-foreign", undo)
        assert (await _get(client, f"/plans/{foreign['plan_id']}"))["conflicts"] == [{"relative_path": relative, "code": "PATH_CONFLICT"}]
        target.unlink()
        parked.rename(target)


async def _play_then_roll_back(library, adopted):
    """Adopted links serve full, HEAD and range requests; rolling back restores the legacy bytes and the links stop working."""
    output, legacy, links, media = library.output, library.legacy, adopted.links, library.media
    async with library.session() as (client, runtime):
        for relative, (file_id, _) in legacy.items():
            assert (output / relative).read_text().strip() == links[relative]
            full = await client.get(links[relative], headers={"User-Agent": "Fixture"})
            info = await client.head(links[relative], headers={"User-Agent": "Fixture"})
            partial = await client.get(links[relative], headers={"User-Agent": "Fixture", "Range": "bytes=1-2"})
            assert (full.status_code, full.content) == (200, media[file_id])
            assert (info.status_code, info.content, info.headers["content-length"]) == (200, b"", "4")
            assert (partial.status_code, partial.content, partial.headers["content-range"]) == (206, media[file_id][1:3], "bytes 1-2/4")
        assert library.upstream_calls == [
            (file_id, method, byte_range)
            for file_id in media
            for method, byte_range in (
                ("GET", None),
                ("HEAD", None),
                ("GET", "bytes=1-2"),
            )
        ]
        rollback = await _run(
            client,
            runtime,
            f"/imports/{adopted.import_id}/strm-plans",
            "rollback-preview",
            {
                **adopted.inputs,
                "direction": "rollback",
                "original_plan_id": adopted.plan_id,
            },
        )
        await _execute(client, runtime, rollback["plan_id"], "rollback-execute")
        assert {relative: (output / relative).read_bytes() for relative in legacy} == library.before
        for link in links.values():
            response = await client.get(link)
            assert response.status_code == 403
        assert len(library.upstream_calls) == 6


@pytest.mark.asyncio
@pytest.mark.parametrize("repair", [None, "same-content", "changed-content"])
async def test_existing_strm_paths_play_through_mounted_app_then_rollback(tmp_path, monkeypatch, repair):
    library = await _LegacyLibrary.create(tmp_path, monkeypatch)
    adopted = await _adopt_legacy_strm(library, monkeypatch)
    if repair == "changed-content":
        await _changed_base_url_makes_rollback_stale(library, adopted)
        return
    if repair == "same-content":
        await _repairs_restore_bytes_and_rollback_checks_edits(library, adopted)
    await _play_then_roll_back(library, adopted)
