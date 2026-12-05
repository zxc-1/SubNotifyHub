import httpx
import pytest

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("with_root", (False, True))
async def test_strm_capabilities_reflect_binding_output_root_and_confirmed_analysis(tmp_path, with_root, monkeypatch):
    from domain.media_workflows.library import CloudEntry
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.migrations import apply_migrations
    from tests.media_workflows_fake_drive import FakeDrive
    from tests.media_workflows_support import build_test_app

    db = tmp_path / "media.db"
    await apply_migrations(db)
    MediaSecretVault.initialize(db)
    drive = FakeDrive()
    app = build_test_app(db, enabled=True, allowed_roots=[tmp_path] if with_root else [], drive_factory=lambda _: drive)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime = app.state.media_workflows

        async def capabilities():
            response = await client.get("/api/media/capabilities")
            assert response.status_code == 200
            return response.json()["data"]["features"]

        empty = await capabilities()
        unavailable = {"available": False, "reason": "CREDENTIAL_UNAVAILABLE", "actions": []}
        assert empty["strm"] == unavailable
        assert empty["strm_modes"] == {"raw": unavailable, "organized": unavailable}

        binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
        raw_ready = {"available": True, "reason": None, "actions": ["generate"]}
        features = await capabilities()
        if not with_root:
            no_root = {"available": False, "reason": "PATH_OUTSIDE_ALLOWED_ROOT", "actions": []}
            assert features["strm_modes"] == {"raw": no_root, "organized": no_root}
            assert features["strm"] == no_root
            return
        assert features["strm_modes"]["raw"] == features["strm"] == raw_ready
        assert features["strm_modes"]["organized"] == {"available": False, "reason": "ANALYSIS_REVIEW_REQUIRED", "actions": []}
        movies = {1: ("Moon", 2009), 2: ("Apollo 13", 1995), 3: ("1917", 2019)}
        queries = set()

        async def details(media_type, tmdb_id):
            title, year = movies[tmdb_id]
            return {"id": tmdb_id, "title": title, "release_date": f"{year}-01-01"}

        async def search(media_type, title, year):
            queries.add((media_type, title, year))
            return [await details(media_type, key) for key, film in movies.items() if media_type == "movie" and film == (title, year)]

        monkeypatch.setattr(runtime.catalog, "search", search)
        monkeypatch.setattr(runtime.catalog, "details", details)
        for key, (title, year) in movies.items():
            name = f"{title.replace(' ', '.')}.{year}.1080p.WEB-DL.DDP5.1.mkv"
            drive.add(CloudEntry(binding, str(key), "0", name, False, 100, None, None, None))

        async def run(route, body):
            receipt = await client.post(f"/api/media/{route}", headers={"Idempotency-Key": route}, json=body)
            assert receipt.status_code == 202, receipt.text
            job_id = receipt.json()["data"]["job_id"]
            assert await runtime.run_once(runtime.jobs.clock())
            job = (await client.get(f"/api/media/jobs/{job_id}")).json()["data"]
            assert job["state"] == "succeeded", job
            return job["result"]

        scanned = await run("scans", {"binding_id": binding, "root_id": "0"})
        analyzed = await run("analyses", {"snapshot_id": scanned["snapshot_id"], "mode": "tmdb"})
        analysis_url = "/api/media/analyses/" + analyzed["analysis_id"]
        files = (await client.get(analysis_url + "/files")).json()["data"]["items"]
        assert {("movie", *film) for film in movies.values()} <= queries
        assert {(row["file_id"], row["tmdb_id"], row["decision"]) for row in files} == {(str(key), key, "auto") for key in movies}
        assert (await capabilities())["strm_modes"]["organized"]["reason"] == "ANALYSIS_REVIEW_REQUIRED"
        revision = (await client.get(analysis_url)).json()["data"]["revision"]
        confirmed = await client.post(analysis_url + "/confirm", json={"expected_revision": revision}, headers={"Idempotency-Key": "confirm"})
        assert confirmed.status_code == 200
        assert (await capabilities())["strm_modes"]["organized"] == raw_ready
        changed = await client.patch(
            f"{analysis_url}/matches/{files[0]['match_id']}",
            json={"expected_revision": files[0]["revision"], "decision": "review"},
            headers={"Idempotency-Key": "review"},
        )
        assert changed.status_code == 200, changed.text
        assert (await capabilities())["strm_modes"]["organized"]["reason"] == "ANALYSIS_REVIEW_REQUIRED"


async def test_disabled_capabilities_and_no_storage_side_effects(tmp_path):
    from tests.media_workflows_support import build_test_app

    db = tmp_path / "missing" / "runtime.db"
    app = build_test_app(db, enabled=False)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        cap = (await client.get("/api/media/capabilities")).json()
        assert cap["data"]["enabled"] is False
        assert cap["data"]["backend_instance_id"] is None
        assert cap["data"]["subscription_backend"] == "mediahelp"
        for mode in ("raw", "organized"):
            assert cap["data"]["features"]["strm_modes"][mode] == {"available": False, "reason": "MEDIA_WORKFLOWS_DISABLED", "actions": []}
        for path in ("config", "health", "bindings", "jobs", "events"):
            r = await client.get("/api/media/" + path)
            assert r.status_code == 503 and r.json()["error"]["code"] == "MEDIA_WORKFLOWS_DISABLED"
        assert not db.parent.exists()


async def test_config_conflict_idempotency_and_queue_controls(media_client):
    current = (await media_client.get("/api/media/config")).json()["data"]
    request = {"expected_revision": current["revision"], "patch": {"worker_concurrency": 3, "search": {"max_pages": 4}}}
    first = await media_client.patch("/api/media/config", json=request, headers={"Idempotency-Key": "one"})
    assert first.status_code == 200
    data = first.json()["data"]
    assert data["values"]["worker_concurrency"] == 3
    assert data["values"]["search"]["budget_seconds"] == 120
    assert (await media_client.patch("/api/media/config", json=request, headers={"Idempotency-Key": "one"})).json()["data"] == data
    conflict = await media_client.patch("/api/media/config", json=request, headers={"Idempotency-Key": "two"})
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "REVISION_CONFLICT"
    invalid = await media_client.patch(
        "/api/media/config",
        json={"expected_revision": data["revision"], "patch": {"search": {"password": "should-never-echo"}}},
        headers={"Idempotency-Key": "three"},
    )
    assert invalid.status_code == 422 and "should-never-echo" not in invalid.text
    health = (await media_client.get("/api/media/health")).json()["data"]
    queue = await media_client.patch(
        "/api/media/queue", json={"expected_revision": health["queue_revision"], "paused": True}, headers={"Idempotency-Key": "pause"}
    )
    assert queue.status_code == 200
    assert queue.json()["data"]["queue_paused"] and not queue.json()["data"]["scheduler_paused"]
    assert (await media_client.get("/api/media/health")).json()["data"]["queue_paused"]


async def test_search_defaults_patch_converts_legacy_fields_against_the_new_channel_config(media_client):
    current = (await media_client.get("/api/media/config")).json()["data"]["revision"]
    patch = {
        "search": {"tg": {"channels": [{"channel_id": "public-fixture", "access": "public"}]}},
        "subscription_defaults": {"search_sources": "Pansou,tg,nullbr,future", "search_keywords": "first,second,first"},
    }
    request = {"expected_revision": current, "patch": patch}
    headers = {"Idempotency-Key": "compat-defaults"}
    first = await media_client.patch("/api/media/config", json=request, headers=headers)
    assert first.status_code == 200, first.text
    result = first.json()["data"]
    assert result["warnings"] == [
        {"source": "tg_private", "code": "SEARCH_CHANNEL_UNAVAILABLE"},
        {"source": "nullbr", "code": "SOURCE_REMOVED"},
        {"source": "#4", "code": "SEARCH_SOURCE_UNSUPPORTED"},
    ]
    assert (await media_client.patch("/api/media/config", json=request, headers=headers)).json()["data"] == result
    defaults = (await media_client.get("/api/media/subscription-defaults")).json()["data"]
    assert defaults["revision"] == result["revision"]
    assert defaults["policy"]["search_keywords"] == ["first", "second"]
    assert defaults["policy"]["search_sources"] == ["pansou", "tg_public"]
    assert defaults["policy"]["enable_rapid"] is False
    for index, keywords in enumerate([["x" * 101], "1,2,3,4,5,6"]):
        invalid = await media_client.patch(
            "/api/media/config",
            json={"expected_revision": defaults["revision"], "patch": {"subscription_defaults": {"search_keywords": keywords}}},
            headers={"Idempotency-Key": f"bad-keywords-{index}"},
        )
        assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "VALIDATION_ERROR"
    response = await media_client.patch(
        "/api/media/config",
        json={"expected_revision": defaults["revision"], "patch": {"subscription_defaults": {"search_sources": []}}},
        headers={"Idempotency-Key": "clear-sources"},
    )
    assert response.status_code == 200
    assert (await media_client.get("/api/media/subscription-defaults")).json()["data"]["policy"]["search_sources"] == []


async def test_defaults_diagnostics_omit_arbitrary_source_text_in_responses_and_receipts(media_client):
    marker = "fixture_private_value"
    key_like_marker = "fixturetokenabcdefg"
    body = {"expected_revision": 1, "patch": {"subscription_defaults": {"search_sources": f"pansou,,https://example.test/?code={marker},{key_like_marker}"}}}
    response = await media_client.patch("/api/media/config", json=body, headers={"Idempotency-Key": "redacted-sources"})
    assert response.status_code == 200
    assert response.json()["data"]["warnings"] == [
        {"source": "#3", "code": "SEARCH_SOURCE_UNSUPPORTED"},
        {"source": "#4", "code": "SEARCH_SOURCE_UNSUPPORTED"},
    ]
    row = await media_client.runtime.db.fetchone("SELECT response_json FROM mw_idempotency WHERE request_key='redacted-sources'")
    assert all(value not in response.text and value not in row["response_json"] for value in (marker, key_like_marker))


async def test_config_target_requires_a_verified_binding_and_a_complete_directory_pair(tmp_path):
    from domain.media_workflows.library import CloudEntry
    from integrations.media_workflows.credentials import credential_ref
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.migrations import apply_migrations
    from tests.media_workflows_fake_drive import FakeDrive
    from tests.media_workflows_support import build_test_app

    path = tmp_path / "directory.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        db = app.state.media_workflows.db
        await db.execute("INSERT INTO mw_bindings VALUES ('a','pan115','pa',?,1,'verified',1,1)", (credential_ref("fixture-a"),))
        drive.add(CloudEntry("a", "42", "0", "A folder", True, 0, None, None, None))
        drive.add(CloudEntry("b", "42", "0", "B folder", True, 0, None, None, None))

        async def save(target, revision, key):
            return await client.patch(
                "/api/media/config",
                json={"expected_revision": revision, "patch": {"subscription_defaults": {"target": target}}},
                headers={"Idempotency-Key": key},
            )

        original = await save({"binding_id": "a", "root_id": "42"}, 1, "a")
        assert original.status_code == 200
        await db.execute("UPDATE mw_bindings SET state='retired' WHERE binding_id='a'")
        await db.execute("INSERT INTO mw_bindings VALUES ('b','pan115','pb',?,1,'verified',2,2)", (credential_ref("fixture-b"),))
        assert (await save({"binding_id": "b"}, 2, "partial")).status_code == 422
        assert (await save({"binding_id": "a", "root_id": "42"}, 2, "retired")).status_code == 409
        assert (await save({"binding_id": "b", "root_id": "missing"}, 2, "gone")).status_code == 404
        replay = await save({"binding_id": "a", "root_id": "42"}, 1, "a")
        assert replay.json()["data"] == original.json()["data"]
        assert (await save({"binding_id": "b", "root_id": "42"}, 2, "b")).status_code == 200
        reset = await save(None, 3, "reset")
        assert reset.status_code == 200 and reset.json()["data"]["values"]["subscription_defaults"]["target"] is None


@pytest.mark.parametrize("change,expected_code", [("binding", "CREDENTIAL_UNAVAILABLE"), ("config", "REVISION_CONFLICT")])
async def test_config_directory_save_rechecks_state_after_reading_the_drive(media_client, monkeypatch, change, expected_code):
    import asyncio

    from domain.media_workflows.library import CloudEntry
    from integrations.media_workflows.credentials import credential_ref
    from tests.media_workflows_fake_drive import FakeDrive

    runtime = media_client.runtime
    await runtime.db.execute("INSERT INTO mw_bindings VALUES ('a','pan115','pa',?,1,'verified',1,1)", (credential_ref("fixture"),))
    drive = FakeDrive()
    drive.add(CloudEntry("a", "42", "0", "Folder", True, 0, None, None, None))
    stat = drive.stat

    async def stat_with_change(binding_id, file_id):
        directory = await stat(binding_id, file_id)
        if change == "binding":
            await runtime.db.execute("UPDATE mw_bindings SET state='retired' WHERE binding_id='a'")
        else:
            competing = await media_client.patch(
                "/api/media/config", json={"expected_revision": 1, "patch": {"timezone": "UTC"}}, headers={"Idempotency-Key": "competing-config"}
            )
            assert competing.status_code == 200
        return directory

    monkeypatch.setattr(drive, "stat", stat_with_change)
    monkeypatch.setattr(runtime.library_commands, "drive", drive)
    result = await asyncio.wait_for(
        media_client.patch(
            "/api/media/config",
            json={"expected_revision": 1, "patch": {"subscription_defaults": {"target": {"binding_id": "a", "root_id": "42"}}}},
            headers={"Idempotency-Key": "racing-target"},
        ),
        timeout=3,
    )
    assert result.json()["error"]["code"] == expected_code
    assert (await runtime.config.get())["values"]["subscription_defaults"]["target"] is None
    assert await runtime.db.fetchone("SELECT request_key FROM mw_idempotency WHERE request_key='racing-target'") is None


async def test_anonymous_request_and_unknown_schema_do_not_create_runtime(tmp_path):
    from tests.media_workflows_support import build_test_app

    for authenticated, expected in ((False, 401), (True, 503)):
        path = tmp_path / "missing.db"
        app = build_test_app(path, enabled=True, authenticated=authenticated)
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            result = await client.get("/api/media/config")
            assert result.status_code == expected
            if authenticated:
                assert result.json()["error"]["code"] == "MEDIA_SCHEMA_REQUIRED"
                cap = (await client.get("/api/media/capabilities")).json()["data"]
                assert cap["backend_instance_id"] is None
    assert not path.exists()


async def test_analysis_and_organization_routes_use_mounted_runtime(media_client):
    from admin.routes import router

    paths = {r.path for r in router.routes}
    assert {"/api/media/analyses", "/api/media/organization-plans", "/api/media/catalog/search"} <= paths
    missing = await media_client.get("/api/media/analyses/absent")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "NOT_FOUND"
    request = {"analysis_id": "absent", "analysis_revision": 1, "selection": {"match_ids": ["absent"]}, "target_root_id": "0"}
    preview = await media_client.post("/api/media/organization-plans", headers={"Idempotency-Key": "unknown"}, json=request)
    assert preview.status_code == 404 and preview.json()["error"]["code"] == "NOT_FOUND"


async def test_jobs_actions_and_legacy_route_composition(media_client):
    from admin.routes import router
    from domain.media_workflows.models import CommandContext, JobCommand

    assert {"/api/media/capabilities", "/api/media/jobs", "/api/media/events"} <= {r.path for r in router.routes}
    runtime = media_client.runtime
    ctx = CommandContext("admin:other", "forward", "trigger", "trace-xyz", runtime.backend_instance_id)
    job = await runtime.jobs.create(JobCommand("library.scan", "root:0", "one", {}, 1, "library:default", ctx))
    url = f"/api/media/jobs/{job.job_id}"
    r = (await media_client.get("/api/media/jobs", params={"origin": "forward", "trace_id": "trace-xyz"})).json()["data"]
    assert [i["job_id"] for i in r["items"]] == [job.job_id]
    assert (await media_client.get(url)).json()["data"]["context"]["origin"] == "forward"
    assert (await media_client.get(url + "/events")).json()["data"]["items"][0]["event_type"] == "job.created"
    body = {"expected_revision": job.revision}
    assert (await media_client.post(url + "/cancel", json=body)).status_code == 422
    cancel = await media_client.post(url + "/cancel", json=body, headers={"Idempotency-Key": "cancel"})
    assert cancel.status_code == 202 and cancel.json()["data"]["state"] == "cancelled"
    assert (await media_client.post(url + "/cancel", json=body, headers={"Idempotency-Key": "cancel"})).json()["data"] == cancel.json()["data"]
