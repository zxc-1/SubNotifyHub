import hashlib
from base64 import b32encode
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

import httpx
import pytest

from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.library.planner import cloud_identity
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.events import wall_time_ms
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app

_BTIH = "ab" * 20


class OfflineDrive(FakeDrive):
    def __init__(self, btih=_BTIH):
        super().__init__()
        self.btih = btih
        self.submissions = []
        self.downloaded = False

    async def offline_submit(self, binding_id, magnet, parent_id):
        assert self.btih in magnet and parent_id != "0"
        self.submissions.append((binding_id, parent_id))

    async def offline_page(self, binding_id, page):
        tasks = []
        if self.downloaded:
            ((binding, stage),) = self.submissions
            assert binding == binding_id
            tasks.append({"info_hash": self.btih, "status": 2, "wp_path_id": stage})
        return {"page": page, "page_count": 1, "tasks": tasks}

    def finish_download(self, files):
        ((binding, stage),) = self.submissions
        entries = tuple(
            CloudEntry(binding, file_id, stage, name, False, 50, hashlib.sha1(file_id.encode()).hexdigest(), None, None) for file_id, name in files.items()
        )
        for entry in entries:
            self.add(entry)
        self.downloaded = True
        return entries


class Catalog:
    def __init__(self, series_year=2024):
        self.series_year = series_year

    async def fetch_detail(self, kind, tmdb_id, *, append_to_response):
        assert tmdb_id == 42
        if kind == "movie":
            return {"id": 42, "title": "Film", "release_date": "2024-01-01"}
        return {
            "id": 42,
            "name": "Film",
            "first_air_date": f"{self.series_year}-01-01",
            "status": "Ended",
            "seasons": [{"season_number": 1, "episode_count": 3, "air_date": "2024-01-01"}],
        }

    async def get_json(self, path):
        assert path == "/tv/42/season/1"
        return {"season_number": 1, "episodes": [{"episode_number": number, "air_date": "2024-01-01"} for number in range(1, 4)]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "expected_name", "legacy_receipt", "series_year"),
    [
        pytest.param("movie", "Film.2024.2160p.mkv", False, 2024, id="movie-matching-year"),
        pytest.param("movie", "Film.tmdb-42.2160p.mkv", False, 2024, id="movie-explicit-id"),
        pytest.param("movie", None, True, 2024, id="legacy-receipt-rechecks-movie-identity"),
        pytest.param("tv", None, False, 2024, id="tv-fills-needed-episodes-from-shared-output"),
        pytest.param("tv", None, False, 2023, id="tv-season-year-survives-offline-output-verification"),
    ],
)
async def test_offline_output_is_classified_again_before_inventory_and_strm(tmp_path, kind, expected_name, legacy_receipt, series_year):
    path, output = tmp_path / "media.db", tmp_path / "strm"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive, now = OfflineDrive(), [wall_time_ms()]
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[output])
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
        runtime = app.state.media_workflows
        runtime.catalog._gateway = Catalog(series_year)
        runtime.jobs.clock = lambda: now[0]
        runtime.runner._clock = runtime.jobs.clock
        binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id

        async def command(method, route, key, body):
            response = await client.request(method, "/api/media/" + route, headers={"Idempotency-Key": key}, json=body)
            assert response.is_success, response.text
            return response.json()["data"]

        await command("PATCH", "config", "config", {"expected_revision": 1, "patch": {"search": {"sources": [{"id": "manual", "enabled": True}]}}})
        profile = await command(
            "POST",
            "strm-profiles",
            "profile",
            {
                "name": "Film",
                "binding_id": binding,
                "cloud_root_id": "0",
                "output_root": str(output),
                "base_url": "https://media.test",
            },
        )
        selection = {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"max_episode": 2}}} if kind == "tv" else {}
        created = await command(
            "POST",
            "subscriptions",
            "subscribe",
            {
                "media_type": kind,
                "tmdb_id": 42,
                "title": "Film",
                "target": {"binding_id": binding, "root_id": "0"},
                "selection": selection,
                "lifecycle": "paused",
                "strm_profile_id": profile["profile_id"],
                "policy": {"search_sources": ["manual"], "generate_strm": True, "quality": {"min_resolution": "2160p"}, "postprocess": {"notify": True}},
            },
        )
        sub = f"subscriptions/{created['subscription']['subscription_id']}"
        release = f"Film.{series_year}.S01E01.2160p" if kind == "tv" else "Film.2024.2160p"
        magnet = "magnet:?" + urlencode({"xt": f"urn:btih:{_BTIH}", "dn": release})
        source = await command("POST", sub + "/sources", "source", {"expected_revision": 1, "url": magnet})
        resumed = await command("POST", sub + "/resume", "resume", {"expected_revision": source["revision"]})
        job = await command("POST", sub + "/run", "run", {"expected_revision": resumed["revision"]})
        parent_id = job["job_id"]
        child = await advance_job(runtime.runner, runtime.jobs, parent_id, now=now, child_kind="acquisition.offline")
        child_id = child["job_id"]
        assert await runtime.run_once(now[0])
        child = await runtime.jobs.get(child_id)
        assert child["state"] == "waiting_external" and len(drive.submissions) == 1, child

        if kind == "tv":
            files = {f"episode-{n}": f"Film.2024.S01E0{n}.2160p.mkv" for n in range(1, 4)}
            verified_ids = {"episode-1", "episode-2", "episode-3"}
            promoted = {"episode-1": (1, 1), "episode-2": (1, 2)}
        else:
            files = {"tv": "Film.2024.S01E01.2160p.mkv", "unproven": "Film.2160p.mkv", "wrong-id": "Film.2024.tmdb-43.2160p.mkv"}
            if expected_name:
                files["movie"] = expected_name
            verified_ids = {"movie"} if expected_name else set(files)
            promoted = {"movie": (-1, -1)} if expected_name else {}
        entries = drive.finish_download(files)

        if legacy_receipt:
            # Simulate a completed pre-fix receipt with the real stage identity and file facts.
            now[0] = child["available_at_ms"]
            claim = await runtime.jobs.claim_control("legacy-poller", now[0], 60_000, external_kinds=frozenset({"acquisition.offline"}))
            assert claim is not None and claim.job_id == child_id
            operation = await runtime.db.fetchone("SELECT operation_key FROM mw_operation_receipts WHERE job_id=? AND kind='offline.add'", (child_id,))
            await runtime.receipts.confirm(
                claim,
                operation["operation_key"],
                {
                    "targets": [cloud_identity(entry) for entry in entries],
                    "external_task_id": "offline-historical",
                },
            )
            await runtime.jobs.transition(claim, "queued", available_at_ms=now[0])

        for _ in range(50):
            if not await runtime.run_once(now[0]):
                now[0] += 5_000
            parent = await runtime.jobs.get(parent_id)
            if parent["state"] in {"succeeded", "partial_success", "failed", "waiting_review"}:
                break
        child = await runtime.jobs.get(child_id)
        assert child["state"] == "succeeded", child
        assert {target["file_id"] for target in child["result"]["targets"]} == verified_ids
        assert parent["state"] == ("succeeded" if promoted else "failed"), parent
        notice = await runtime.db.fetchone(
            """SELECT json_extract(payload_json,'$.counts.saved_files'),json_extract(payload_json,'$.counts.saved_bytes'),
                      json_extract(payload_json,'$.counts.changed') FROM mw_outbox WHERE job_id=? AND kind='notify'""",
            (parent_id,),
        )
        assert tuple(notice) == (len(promoted), sum(entry.size for entry in entries if entry.file_id in promoted), len(promoted))
        if not promoted:
            assert parent["error"]["code"] == "OFFLINE_OUTPUT_NO_MATCH"
        assert {
            row["file_id"]: (row["season"], row["episode"]) for row in await runtime.db.fetchall("SELECT file_id,season,episode FROM mw_episode_files")
        } == promoted
        stage = drive.submissions[0][1]
        assert {file_id: drive.entries[binding, file_id].parent_id for file_id in files} == {
            file_id: ("0" if file_id in promoted else stage) for file_id in files
        }
        assert {artifact.name for artifact in output.rglob("*.strm")} == {files[file_id].removesuffix(".mkv") + ".strm" for file_id in promoted}


@pytest.mark.asyncio
@pytest.mark.parametrize("historical_targets", [False, True], ids=["current-download", "recheck-shared-receipt"])
async def test_manual_movie_file_digest_survives_reopen_and_matches_only_its_release(tmp_path, historical_targets):
    path, output = tmp_path / "media.db", tmp_path / "strm"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    title, tmdb_id = "Big Buck Bunny", 10378
    release = "Big Buck Bunny - Official Blender Foundation Short Film 2160p.mp4"
    size, sha1 = 551519090, "9e0051e4228355259064c87c0b49a25717b4b624"
    btih = "7e4ccd99b94741512fa54720b48aa0314d400e13"
    drive, now = OfflineDrive(btih), [wall_time_ms()]

    class MovieCatalog:
        async def fetch_detail(self, kind, identity, *, append_to_response):
            assert (kind, identity) == ("movie", tmdb_id)
            return {"id": tmdb_id, "title": title, "release_date": "2008-04-10"}

    @asynccontextmanager
    async def open_app():
        app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[output])
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
            runtime = app.state.media_workflows
            runtime.catalog._gateway = MovieCatalog()
            runtime.jobs.clock = lambda: now[0]
            runtime.runner._clock = runtime.jobs.clock

            async def command(method, route, key, body):
                reply = await client.request(method, "/api/media/" + route, headers={"Idempotency-Key": key}, json=body)
                assert reply.is_success, reply.text
                return reply.json()["data"]

            yield runtime, command

    async with open_app() as (runtime, command):
        binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
        await command("PATCH", "config", "config", {"expected_revision": 1, "patch": {"search": {"sources": [{"id": "manual", "enabled": True}]}}})
        profile = await command(
            "POST",
            "strm-profiles",
            "profile",
            {"name": title, "binding_id": binding, "cloud_root_id": "0", "output_root": str(output), "base_url": "https://media.test"},
        )
        item = await command(
            "POST",
            "subscriptions",
            "subscribe",
            {
                "media_type": "movie",
                "tmdb_id": tmdb_id,
                "title": title,
                "target": {"binding_id": binding, "root_id": "0"},
                "lifecycle": "paused",
                "strm_profile_id": profile["profile_id"],
                "policy": {"search_sources": ["manual"], "generate_strm": True, "quality": {"min_resolution": "2160p"}},
            },
        )
        sub = f"subscriptions/{item['subscription']['subscription_id']}"
        params = [("xt", f"urn:btih:{btih}"), ("xt", "urn:sha1:" + b32encode(bytes.fromhex(sha1)).decode()), ("xl", str(size)), ("dn", f"{title} (2008) 2160p")]
        added = await command("POST", sub + "/sources", "source", {"expected_revision": 1, "url": "magnet:?" + urlencode(params)})
        active = await command("POST", sub + "/resume", "resume", {"expected_revision": added["revision"]})
        body = {"expected_revision": active["revision"]}
        run = await command("POST", sub + "/run", "run", body)
        child = await advance_job(runtime.runner, runtime.jobs, run["job_id"], now=now, child_kind="acquisition.offline")
        child_id = child["job_id"]
        assert await runtime.run_once(now[0])
        ((_, stage),) = drive.submissions
        files = [
            ("wrong-size", f"{title} (2008) 2160p.mkv", size - 1, sha1),
            ("wrong-hash", f"{title}.2008.2160p.mp4", size, "a" * 40),
            ("wrong-title", "Sintel - Official Short Film 2160p.mp4", size, sha1),
            ("wrong-year", f"{title} (2018) 2160p.mp4", size, sha1),
            ("wrong-tmdb", f"{title}.tmdb-42.2160p.mp4", size, sha1),
            ("episode", f"{title}.S01E01.2160p.mp4", size, sha1),
            ("right-release", release, size, sha1.upper()),
        ]
        entries = [CloudEntry(binding, file_id, stage, name, False, length, digest, None, None) for file_id, name, length, digest in files]
        for entry in entries:
            drive.add(entry)
        drive.downloaded = True
        now[0] = (await runtime.jobs.get(child_id))["available_at_ms"]
        if historical_targets:
            claim = await runtime.jobs.claim_control("older-poller", now[0], 60000, external_kinds=frozenset({"acquisition.offline"}))
            assert claim and claim.job_id == child_id
            operation = await runtime.db.fetchone("SELECT operation_key FROM mw_operation_receipts WHERE job_id=? AND kind='offline.add'", (child_id,))
            await runtime.receipts.confirm(
                claim, operation["operation_key"], {"targets": [cloud_identity(row) for row in entries], "external_task_id": "earlier-download"}
            )
            await runtime.jobs.transition(claim, "queued", available_at_ms=now[0])

    async with open_app() as (runtime, command):
        for _ in range(50):
            if not await runtime.run_once(now[0]):
                now[0] += 5000
            parent = await runtime.jobs.get(run["job_id"])
            if parent["state"] in {"succeeded", "failed", "partial_success", "waiting_review"}:
                break
        if not historical_targets:
            child = await runtime.jobs.get(child_id)
            assert {target["file_id"] for target in child["result"]["targets"]} == {"right-release"}
        assert parent["state"] == "succeeded", parent
        rows = await runtime.db.fetchall("SELECT file_id,tmdb_id FROM mw_episode_files")
        assert [(row["file_id"], row["tmdb_id"]) for row in rows] == [("right-release", tmdb_id)]
        assert {entry.file_id for entry in drive.entries.values() if not entry.is_dir and entry.parent_id == "0"} == {"right-release"}
        assert [p.name for p in output.rglob("*.strm")] == [Path(release).with_suffix(".strm").name]
        assert (await command("POST", sub + "/run", "run", body))["job_id"] == run["job_id"]
        assert len(drive.submissions) == 1
