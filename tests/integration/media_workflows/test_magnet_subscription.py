"""Run a season pack through discovery, restart, selective delivery and STRM."""

import hashlib
from contextlib import asynccontextmanager
from dataclasses import replace

import httpx
import pytest

from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.pansou import PansouSource
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.events import wall_time_ms
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app

BTIH = "ab" * 20


class PackDrive(FakeDrive):
    def __init__(self):
        super().__init__()
        self.submissions = []
        self.complete = False
        self.delay_move = False
        self.pending_move = None

    async def move(self, binding_id, file_id, parent_id, operation_key):
        if self.delay_move:
            self.delay_move = False
            self.pending_move = (binding_id, file_id, parent_id)
            self.calls.append(("move", binding_id, file_id, parent_id, operation_key))
            raise TimeoutError("move accepted but not yet visible")
        return await super().move(binding_id, file_id, parent_id, operation_key)

    def finish_move(self):
        binding, file_id, parent = self.pending_move
        self.add(replace(self.entries[binding, file_id], parent_id=parent))
        self.pending_move = None

    async def offline_submit(self, binding_id, magnet, parent_id):
        assert parent_id != "0" and BTIH in magnet
        self.submissions.append((binding_id, parent_id))
        raise TimeoutError("reply lost after the server accepted the download")

    async def offline_page(self, binding_id, page):
        tasks = []
        if page == 1:
            tasks.append({"info_hash": "cd" * 20, "status": 2, "wp_path_id": "unrelated"})
        elif self.submissions and self.complete:
            ((binding, stage),) = self.submissions
            assert binding == binding_id
            tasks.append({"info_hash": BTIH, "status": 2, "wp_path_id": stage})
        return {"page": page, "page_count": 2, "tasks": tasks}

    def finish_download(self):
        ((binding, stage),) = self.submissions
        self.add(CloudEntry(binding, "series", stage, "Show.2024", True, 0, None, None, None))
        self.add(CloudEntry(binding, "season", "series", "Season 1", True, 0, None, None, None))
        for file_id, name in {
            "one": "Show.2024.S01E01.2160p.mkv",
            "two": "E02.2160p.mkv",
            "three": "E03.2160p.mkv",
            "four": "E04.2160p.mkv",
            "mixed": "Show.S01E02-E03.2160p.mkv",
            "low": "Show.S01E03.720p.mkv",
            "wrong": "Other.S01E03.2160p.mkv",
        }.items():
            self.add(CloudEntry(binding, file_id, "season", name, False, 50, hashlib.sha1(file_id.encode()).hexdigest(), None, None))
        self.complete = True


class Catalog:
    async def fetch_detail(self, kind, tmdb_id, *, append_to_response):
        assert (kind, tmdb_id) == ("tv", 42)
        return {"id": 42, "name": "Show", "first_air_date": "2024-01-01", "status": "Ended", "seasons": [{"season_number": 1, "episode_count": 4}]}

    async def get_json(self, path):
        assert path == "/tv/42/season/1"
        return {"season_number": 1, "episodes": [{"episode_number": n, "air_date": "2024-01-01"} for n in range(1, 5)]}


_OUTBOX_QUERY = "SELECT job_id,kind FROM mw_outbox ORDER BY source_event_id,kind"


def _forbid_network(*args, **kwargs):
    pytest.fail("The native season delivery attempted an unmocked network request")


def _pansou_release(release):
    async def search(url, params, timeout):
        assert url == "https://search.invalid/api/search" and params["kw"] == "Show"
        return httpx.Response(
            200, json={"code": 0, "data": {"total": 1, "merged_by_type": {"magnet": [{"note": release, "url": f"magnet:?xt=urn:btih:{BTIH}"}]}}}
        )

    return search


async def _command(client, method, endpoint, key, body):
    response = await client.request(method, "/api/media/" + endpoint, headers={"Idempotency-Key": key}, json=body)
    assert response.is_success, response.text
    return response.json()["data"]


class _SeasonRun:
    """Database, STRM output, drive and clock shared by every restarted session of one season-pack run."""

    def __init__(self, path, output, monkeypatch):
        self.path, self.output, self.monkeypatch = path, output, monkeypatch
        self.drive, self.now = PackDrive(), [wall_time_ms()]
        self.binding = self.job_id = self.profile = self.existing = None

    @asynccontextmanager
    async def session(self):
        app = build_test_app(self.path, enabled=True, drive_factory=lambda _: self.drive, allowed_roots=[self.output])
        runtime = app.state.media_workflows
        runtime.backend = runtime.settings.MEDIA_SUBSCRIPTION_BACKEND = "native"
        runtime.settings.MEDIAHELP_BASE = "https://legacy-mediahelp.example.test"
        runtime.settings.MEDIAHELP_TOKEN = "fixture-legacy-token"
        self.monkeypatch.setattr("ports.settings_provider._PROVIDER_SINGLETON", lambda: runtime.settings)
        self.monkeypatch.setattr("forward_bridge.config._cur_settings", lambda: runtime.settings)
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
            capabilities = await client.get("/api/media/capabilities")
            assert capabilities.status_code == 200, capabilities.text
            assert capabilities.json()["data"]["subscription_backend"] == "native"
            runtime.catalog._gateway = Catalog()
            runtime.jobs.clock = lambda: self.now[0]
            runtime.runner._clock = runtime.jobs.clock
            yield runtime, client


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("release", "recovery"),
    [
        ("Show.2024.S01E01-E04.2160p", "normal"),
        ("Show.2024.S01.Complete.2160p", "normal"),
        ("Show.2024.S01.Complete.2160p", "late_move"),
        ("Show.2024.S01.Complete.2160p", "overlap"),
        ("Show.2024.S01.Complete.2160p", "overlap_late_move"),
        ("Show.2024.S01.Complete.2160p", "overlap_leaf_gone"),
        ("Show.2024.S01.Complete.2160p", "overlap_combined"),
        ("Show.2024.S01.Complete.2160p", "replay_registered_output"),
        ("Show.2024.S01.Complete.2160p", "overlap_only_existing"),
        ("Show.2024.S01.Complete.2160p", "old_receipt"),
        ("Show.2024.S01.Complete.2160p", "relocated_source"),
    ],
)
async def test_download_once_deliver_only_matching_files_after_restart(tmp_path, monkeypatch, release, recovery):
    path, output = tmp_path / "media.db", tmp_path / "strm"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    run = _SeasonRun(path, output, monkeypatch)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _forbid_network)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _forbid_network)
    monkeypatch.setattr(PansouSource, "_get", staticmethod(_pansou_release(release)))

    async with run.session() as (runtime, client):
        await _submit_pack_download(run, runtime, client, recovery)
    await _disturb_before_restart(run, recovery)
    async with run.session() as (runtime, client):
        parent = await _settle_parent(run, runtime)
        if recovery == "relocated_source":
            await _assert_relocated_source_is_not_delivered(run, runtime, parent)
            return
        if recovery in {"replay_registered_output", "overlap_only_existing"}:
            _assert_one_selected_episode_missing(run, parent, recovery)
            return
        assert parent["state"] == "succeeded", parent
        if recovery.startswith("overlap"):
            await _assert_overlap_moves_only_the_new_episode(run, runtime, parent, recovery)
            return
        await _assert_selected_episodes_delivered(run, runtime, parent)
        await _assert_library_runs_keep_delivered_strm(run, runtime, client)


async def _submit_pack_download(run, runtime, client, recovery):
    """Subscribe with an immediate run: the offline download is submitted once, its reply is lost, nothing is delivered yet."""
    from application.usecases.media_workflows.transfer_jobs import record_inventory_file
    from domain.media_workflows.library import EpisodeKey

    drive, now, output = run.drive, run.now, run.output
    run.binding = binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
    if recovery.startswith("overlap"):
        run.existing = CloudEntry(binding, "existing", "0", "Show.2024.S01E01.2160p.mkv", False, 50, "9" * 40, None, None)
        drive.add(run.existing)
        async with runtime.db.transaction() as tx:
            await record_inventory_file(tx, run.existing, (EpisodeKey("tv", 42, 1, 1),), now[0])
    await _command(
        client,
        "PATCH",
        "config",
        "config",
        {"expected_revision": 1, "patch": {"search": {"sources": [{"id": "pansou", "enabled": True}], "pansou": {"base_url": "https://search.invalid"}}}},
    )
    run.profile = await _command(
        client,
        "POST",
        "strm-profiles",
        "profile",
        {
            "name": "TV",
            "binding_id": binding,
            "cloud_root_id": "0",
            "output_root": str(output),
            "base_url": "https://media.test",
        },
    )
    created = await _command(
        client,
        "POST",
        "subscriptions",
        "subscribe",
        {
            "media_type": "tv",
            "tmdb_id": 42,
            "title": "Show",
            "target": {"binding_id": binding, "root_id": "0"},
            "selection": {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"min_episode": 1, "max_episode": 3, "exclude_episodes": [2]}}},
            "strm_profile_id": run.profile["profile_id"],
            "run_immediately": True,
            "policy": {
                "generate_strm": not recovery.startswith("overlap"),
                "quality": {"min_resolution": "2160p"},
                "postprocess": {"emby_refresh": True, "notify": True},
            },
        },
    )
    run.job_id = created["initial_job"]["job_id"]
    await advance_job(runtime.runner, runtime.jobs, run.job_id, now=now, child_kind="acquisition.offline")
    assert await runtime.run_once(now[0])
    assert len(drive.submissions) == 1
    assert not list(output.rglob("*.strm"))
    assert [tuple(row) for row in await runtime.db.fetchall(_OUTBOX_QUERY)] == [(None, "notify")]


async def _disturb_before_restart(run, recovery):
    """Finish the download, then set up the interruption or drift that ``recovery`` names."""
    drive = run.drive
    drive.finish_download()
    if recovery in {"replay_registered_output", "overlap_only_existing"}:
        del drive.entries[run.binding, "three"]
    if recovery == "replay_registered_output":
        await _interrupt_inventory_recheck(run)
    if recovery == "overlap_combined":
        drive.add(replace(drive.entries[run.binding, "three"], name="Show.S01E01E03.2160p.mkv"))
    if recovery in {"old_receipt", "relocated_source", "overlap_leaf_gone"}:
        await _complete_download_then_drift(run, recovery)
    if recovery in {"late_move", "overlap_late_move"}:
        await _accept_move_late(run)


async def _interrupt_inventory_recheck(run):
    """Deliver the first file, then fail the inventory recheck before the acquire checkpoint is written."""
    drive, now = run.drive, run.now
    async with run.session() as (runtime, client):
        stat = drive.stat

        async def interrupt_recheck(binding_id, file_id):
            if file_id == "one" and await runtime.db.fetchone("SELECT 1 FROM mw_episode_files WHERE file_id='one'"):
                raise TimeoutError("file delivered; inventory recheck unavailable before acquire checkpoint")
            return await stat(binding_id, file_id)

        with run.monkeypatch.context() as patch:
            patch.setattr(drive, "stat", interrupt_recheck)
            for _ in range(40):
                if not await runtime.run_once(now[0]):
                    now[0] += 5000
                parent = await runtime.jobs.get(run.job_id)
                if parent["state"] == "waiting_retry" and parent["error"]["code"] == "INVENTORY_UNAVAILABLE":
                    break
            else:
                pytest.fail(f"inventory interruption was not reached: {parent['state']}")
        assert [call[2] for call in drive.calls if call[0] == "move"] == ["one"]


async def _complete_download_then_drift(run, recovery):
    """Let the offline download finish without delivering, then drop its stored paths, move its source, or delete a file."""
    drive, now = run.drive, run.now
    async with run.session() as (runtime, client):
        for _ in range(40):
            if not await runtime.run_once(now[0]):
                now[0] += 5000
            completed = await runtime.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='acquisition.offline' AND state='succeeded'")
            if completed:
                break
        assert completed
        assert not any(call[0] == "move" for call in drive.calls)
        if recovery == "old_receipt":
            await runtime.db.execute(
                "UPDATE mw_operation_receipts SET receipt_json=json_remove(receipt_json,'$.parent_names_by_file') WHERE kind='offline.add' AND job_id=?",
                (completed["job_id"],),
            )
            await runtime.db.execute(
                "UPDATE mw_jobs SET result_json=json_remove(result_json,'$.parent_names_by_file') WHERE job_id=?",
                (completed["job_id"],),
            )
        elif recovery == "relocated_source":
            drive.add(replace(drive.entries[run.binding, "series"], parent_id="0"))
        else:
            del drive.entries[run.binding, "one"]


async def _accept_move_late(run):
    """The promotion move is accepted but not visible yet: the run keeps reconciling and writes no STRM until it lands."""
    drive, now = run.drive, run.now
    drive.delay_move = True
    async with run.session() as (runtime, client):
        for _ in range(40):
            if not await runtime.run_once(now[0]):
                now[0] += 5000
            if drive.pending_move:
                break
        assert drive.pending_move
        assert (await runtime.jobs.get(run.job_id))["state"] == "reconciling"
        now[0] += 30_000
        assert await runtime.run_once(now[0])
        assert (await runtime.jobs.get(run.job_id))["state"] == "reconciling"
        assert not list(run.output.rglob("*.strm"))
    drive.finish_move()


async def _settle_parent(run, runtime):
    for _ in range(40):
        if not await runtime.run_once(run.now[0]):
            run.now[0] += 5000
        parent = await runtime.jobs.get(run.job_id)
        if parent["state"] in {"succeeded", "partial_success", "failed", "waiting_review"}:
            break
    return parent


async def _assert_relocated_source_is_not_delivered(run, runtime, parent):
    assert not any(call[0] == "move" for call in run.drive.calls)
    assert parent["state"] in {"waiting_review", "failed"}
    assert not await runtime.db.fetchall("SELECT 1 FROM mw_episode_files")
    assert not list(run.output.rglob("*.strm"))


def _assert_one_selected_episode_missing(run, parent, recovery):
    counts = parent["result"]["counts"]
    assert (counts["verified"], counts["missing"]) == (1, 1)
    if recovery == "replay_registered_output":
        assert (parent["state"], parent["result"]["outcome"], counts["failed"]) == ("succeeded", "updated", 0)
        assert [call[2] for call in run.drive.calls if call[0] == "move"] == ["one"]
    else:
        assert (parent["state"], parent["error"]["code"], counts["failed"]) == ("partial_success", "OFFLINE_OUTPUT_NO_MATCH", 1)
        assert not any(call[0] == "move" for call in run.drive.calls)
    assert len(run.drive.submissions) == 1


async def _assert_overlap_moves_only_the_new_episode(run, runtime, parent, recovery):
    drive, binding = run.drive, run.binding
    assert parent["result"]["counts"] == {"wanted": 2, "verified": 2, "waiting": 0, "unknown": 0, "missing": 0, "failed": 0}
    assert drive.entries[binding, "existing"] == run.existing
    if recovery != "overlap_leaf_gone":
        assert drive.entries[binding, "one"].parent_id == "season"
    assert drive.entries[binding, "three"].parent_id == "0"
    assert [call[2] for call in drive.calls if call[0] == "move"] == ["three"]
    assert (3, "three") in {tuple(row) for row in await runtime.db.fetchall("SELECT episode,file_id FROM mw_episode_files")}
    assert len(drive.submissions) == 1


async def _assert_selected_episodes_delivered(run, runtime, parent):
    drive, binding = run.drive, run.binding
    assert (parent["result"]["verified_files"], parent["result"]["committed_artifacts"]) == (2, 2)
    assert {(row["episode"], row["file_id"]) for row in await runtime.db.fetchall("SELECT episode,file_id FROM mw_episode_files")} == {
        (1, "one"),
        (3, "three"),
    }
    assert {call[2] for call in drive.calls if call[0] == "move"} == {"one", "three"}
    assert sum(call[0] == "move" for call in drive.calls) == 2
    assert {target.name for target in run.output.rglob("*.strm")} == {"Show.2024.S01E01.2160p.strm", "E03.2160p.strm"}
    assert len(drive.submissions) == 1
    assert [tuple(row) for row in await runtime.db.fetchall(_OUTBOX_QUERY)] == [
        (None, "notify"),
        (run.job_id, "emby.refresh"),
        (run.job_id, "notify"),
    ]
    assert all(drive.entries[binding, key].parent_id == "season" for key in ("two", "four", "mixed", "low", "wrong"))


async def _assert_library_runs_keep_delivered_strm(run, runtime, client):
    """A later library scan and full / incremental STRM runs keep the delivered STRM files and cover a user folder named like staging."""
    drive, binding, now, output = run.drive, run.binding, run.now, run.output
    personal_dir = "_mw_staging_" + "f" * 24
    drive.add(CloudEntry(binding, "personal", "0", personal_dir, True, 0, None, None, None))
    drive.add(CloudEntry(binding, "family", "personal", "Family.mkv", False, 50, "f" * 40, None, None))

    async def run_job(endpoint, key, body):
        receipt = await _command(client, "POST", endpoint, key, body)
        assert await runtime.run_once(now[0])
        job = await runtime.jobs.get(receipt["job_id"])
        assert job["state"] == "succeeded", job
        return job["result"]

    snapshot = await run_job("scans", "library-scan", {"binding_id": binding, "root_id": "0", "recursive": True})
    endpoint = f"strm-profiles/{run.profile['profile_id']}/runs"
    await run_job(endpoint, "library-full", {"expected_revision": 1, "mode": "full", "snapshot_id": snapshot["snapshot_id"]})
    expected = {"Show.2024.S01E01.2160p.strm", "E03.2160p.strm", f"{personal_dir}/Family.strm"}
    assert {file.relative_to(output).as_posix() for file in output.rglob("*.strm")} == expected
    await run_job(
        endpoint,
        "library-incremental",
        {
            "expected_revision": 1,
            "mode": "incremental",
            "file_refs": [{"binding_id": binding, "file_id": "mixed"}],
        },
    )
    assert {file.relative_to(output).as_posix() for file in output.rglob("*.strm")} == expected
