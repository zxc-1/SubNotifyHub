import asyncio
import json
import multiprocessing
from concurrent.futures import ProcessPoolExecutor

import httpx
import pytest

from integrations.media_workflows.credentials import credential_ref
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.library.legacy_import import canonical_digest
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app


def read_import_after_restart(path, url):
    async def read():
        app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://legacy.test") as client:
            response = await client.get(url)
            assert response.status_code == 200
            return response.json()["data"]

    return asyncio.run(read())


@pytest.mark.asyncio
async def test_get_import_reports_each_field_and_split_profile_without_exposing_source_material(tmp_path):
    path = tmp_path / "import.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive(), allowed_roots=[tmp_path])
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://legacy.test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))).binding_id
        source = await runtime.secrets.put({"url": "https://115.com/s/hidden-share"}, purpose="share_access", owner_ref="library:default", created_at_ms=1)
        sub = {
            "id": "legacy-show",
            "media_type": "tv",
            "tmdb_id": 123,
            "title": "Show",
            "custom_name": "My Show",
            "cloud_account_id": "old",
            "root_id": "100",
            "selected_seasons": [1],
            "season_ranges": {"1": {"min_episode": 2, "max_episode": 5}},
            "video_extensions": ["MKV"],
            "min_file_size_gb": "0.1",
            "max_file_size_gb": "0.2",
            "min_free_space_gb": "0.01",
            "min_file_size": 15,
            "exclude_hdr": ["HDR10"],
            "quality_priority": {"hdr": ["DV"], "resolution": ["2160p"]},
            "quality_preference": "auto",
            "language_preference": "zh",
            "max_validate_links": 12,
            "max_valid_links": 3,
            "validate_interval": 5,
            "search_sources": ["tg", "nullbr", "https://hidden-source.test/input", "hdhive"],
            "enable_rapid": True,
            "manual_sources": [{"secret_ref": "hidden-alias"}, {"secret_ref": "hidden-missing"}],
            "episode_mapping_rules": [{"rule": "hidden-mapping-body"}],
            "enabled": True,
            "cron": "30 1 * * *",
        }
        profile = {
            "id": "legacy-paths",
            "cloud_account_id": "old",
            "enabled": True,
            "minFileSize": 123,
            "path_mappings": [
                {"id": "all", "root_id": "100", "local_path": str(tmp_path / "all")},
                {"id": "nested", "root_id": "101", "local_path": str(tmp_path / "nested"), "enabled": False, "minFileSize": 456},
            ],
        }
        payload = {
            "source_instance_id": "old-host",
            "binding_mapping": {"old": binding},
            "native_base_url": "https://player.test",
            "subscriptions": [sub],
            "strm_profiles": [profile],
            "secret_bindings": {"hidden-alias": source},
        }
        endpoint = "/api/media/imports/mediahelp/preview"
        admitted = await client.post(endpoint, json=payload, headers={"Idempotency-Key": "report"})
        assert admitted.status_code == 202
        job_id = admitted.json()["data"]["job_id"]
        assert (await client.post(endpoint, json=payload, headers={"Idempotency-Key": "report"})).json()["data"]["job_id"] == job_id
        assert await runtime.run_once(runtime.jobs.clock())
        url = "/api/media/imports/" + job_id
        detail = (await client.get(url)).json()["data"]
        definitions = {entry["external_id"]: entry for entry in detail["definitions"]}
        fields = definitions["legacy-show"]["field_report"]
        assert sub.keys() <= fields.keys()
        assert fields["custom_name"] == {"status": "converted", "target": "display_name", "value": "My Show"}
        assert fields["title"]["value"] == "Show" and fields["season_ranges"]["value"]["1"]["min_episode"] == 2
        assert fields["video_extensions"]["value"] == [".mkv"]
        for name, target, count in (
            ("min_file_size_gb", "policy.file_filter.min_bytes", 107374183),
            ("max_file_size_gb", "policy.file_filter.max_bytes", 214748364),
            ("min_free_space_gb", "policy.space_guard.min_free_bytes", 10737419),
        ):
            assert fields[name] == {"status": "converted", "target": target, "value": count}
        assert fields["min_file_size"]["status"] == "requires_review" and fields["min_file_size"]["code"] == "LEGACY_SIZE_UNIT_UNKNOWN"
        assert fields["enable_rapid"]["status"] == "not_applicable" and fields["enable_rapid"]["value"] is False
        assert fields["exclude_hdr"]["value"] == ["HDR10"]
        assert fields["quality_priority"]["status"] == "converted"
        assert fields["quality_preference"]["status"] == "converted" and fields["quality_preference"]["value"] is None
        assert fields["language_preference"]["status"] == "not_applicable" and fields["language_preference"]["original"] == "zh"
        assert fields["manual_sources"]["counts"] == {"total": 2, "unchecked": 1, "requires_rebind": 1}
        assert fields["manual_sources"]["status"] == fields["episode_mapping_rules"]["status"] == fields["cron"]["status"] == "requires_review"
        assert fields["cron"]["code"] == "LEGACY_TIMEZONE_REQUIRED"
        assert fields["search_sources"]["value"] == ["tg_public", "tg_private", "re0"]
        assert {issue["code"]: issue["status"] for issue in fields["search_sources"]["issues"]} == {
            "SOURCE_REMOVED": "not_applicable",
            "SOURCE_UNSUPPORTED": "requires_review",
        }
        for name, target in (("max_validate_links", "max_attempted"), ("max_valid_links", "max_valid_discovered"), ("validate_interval", "interval_seconds")):
            assert fields[name] == {"status": "converted", "target": "policy.validation_budget." + target, "value": sub[name]}
        for ident, enabled, minimum, root in (("all", True, 123, "100"), ("nested", False, 456, "101")):
            fields = definitions["legacy-paths:" + ident]["field_report"]
            assert fields["path_mappings"]["value"] == "legacy:old-host:legacy-paths"
            assert fields["enabled"]["original"] is enabled and fields["enabled"]["value"] is False
            assert fields["minFileSize"] == {"status": "converted", "target": "min_file_size_bytes", "original": minimum, "value": minimum}
            assert fields["local_path"]["value"] == str(tmp_path / ident) and fields["root_id"]["value"] == root
            assert fields["cloud_account_id"]["value"] == binding
        public = json.dumps(detail)
        assert not any(marker in public for marker in (source, "hidden-", "secret_bindings", "identity_hash", 'source_id"'))

        stored = await runtime.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='legacy_preview'", (job_id,))
        document = json.loads(stored[0])["document"]
        assert detail["digest"] == canonical_digest(document)
        assert all(row["digest"] == canonical_digest({k: v for k, v in row.items() if k not in {"digest", "schedule_report"}}) for row in document["rows"])
        assert "field_report" not in stored[0]
        # Older jobs persisted only the schedule/budget summary in their public result.
        for entry in detail["definitions"]:
            entry.pop("field_report")
        await runtime.db.execute("UPDATE mw_jobs SET result_json=? WHERE job_id=?", (json.dumps(detail), job_id))
        reread = (await client.get(url)).json()["data"]
        assert reread["digest"] == detail["digest"] and all(entry["field_report"] for entry in reread["definitions"])
        confirmed = await client.post(
            url + "/commit", json={"digest": detail["digest"], "expected_revision": detail["revision"]}, headers={"Idempotency-Key": "commit"}
        )
        assert confirmed.status_code == 202 and await runtime.run_once(runtime.jobs.clock())
        assert len((await client.get(url)).json()["data"]["mappings"]) == 3

    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        reopened = await asyncio.get_running_loop().run_in_executor(pool, read_import_after_restart, path, url)
    fields = next(row for row in reopened["definitions"] if row["external_id"] == "legacy-show")["field_report"]
    assert fields["quality_preference"]["original"] == "auto" and fields["quality_preference"]["value"] is None
    assert fields["language_preference"]["original"] == "zh" and fields["language_preference"]["status"] == "not_applicable"


@pytest.mark.asyncio
async def test_episode_mapping_review_reopens_from_frozen_preview_and_never_applies_rules(tmp_path):
    path = tmp_path / "import.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    rule = {"resource_season": 2, "resource_episodes_range": [1, 12], "tmdb_season": 1, "tmdb_episodes_range": [13, 24]}
    special = {**rule, "resource_season": 0, "resource_episodes_range": [1, 1], "tmdb_episodes_range": [25, 25]}
    private_url = "https://fixture-private.test/mapping"
    invalid = [
        {"rule": "fixture-private-text"},
        {**rule, "resource_season": True},
        {**rule, "tmdb_episodes_range": [private_url, 24]},
        {**rule, "resource_episodes_range": [12, 1]},
    ]
    cases = [
        ("list", "episode_mapping_rules", [{**rule, "notes": private_url}, *invalid], [rule], len(invalid)),
        ("wrapped", "auto_episode_mappings", {"mappings": [special], "notes": "fixture-private-note"}, [special], 0),
        ("single", "episode_mapping_rules", rule, [rule], 0),
        ("opaque", "auto_episode_mappings", "fixture-private-text", [], 1),
    ]
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://legacy.test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))).binding_id
        base = {"media_type": "tv", "title": "Show", "cloud_account_id": "old", "root_id": "100", "enabled": True}
        subscriptions = [{**base, "id": key, "tmdb_id": i, field: value} for i, (key, field, value, _, _) in enumerate(cases, 1)]
        admission = await client.post(
            "/api/media/imports/mediahelp/preview",
            json={"source_instance_id": "fixture", "binding_mapping": {"old": binding}, "subscriptions": subscriptions},
            headers={"Idempotency-Key": "mapping-review"},
        )
        assert admission.status_code == 202
        job_id = admission.json()["data"]["job_id"]
        assert await runtime.run_once(runtime.jobs.clock())
        url = f"/api/media/imports/{job_id}"
        preview = (await client.get(url)).json()["data"]
        assert preview["can_import"] == len(cases) and "fixture-private" not in json.dumps(preview)
        # A pre-upgrade job cached counts but already froze the original rule material.
        previous = json.loads((await runtime.db.fetchone("SELECT result_json FROM mw_jobs WHERE job_id=?", (job_id,)))[0])
        for warning in previous["warnings"]:
            warning.pop("rules", None)
            warning.pop("unrecognized_count", None)
        await runtime.db.execute("UPDATE mw_jobs SET result_json=? WHERE job_id=?", (json.dumps(previous), job_id))
        commit = await client.post(
            url + "/commit", json={"expected_revision": preview["revision"], "digest": preview["digest"]}, headers={"Idempotency-Key": "commit"}
        )
        assert commit.status_code == 202 and await runtime.run_once(runtime.jobs.clock())
        mappings = (await client.get(url)).json()["data"]["mappings"]
        assert len(mappings) == len(cases)
        for row in mappings:
            item = (await client.get("/api/media/subscriptions/" + row["local_id"])).json()["data"]
            assert item["lifecycle"] == "paused" and item["schedule"]["enabled"] is False
            assert item["selection"]["mode"] == "all" and "resource_episodes_range" not in json.dumps(item)

    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        reopened = pool.submit(read_import_after_restart, path, url).result(timeout=60)
    assert reopened["digest"] == preview["digest"] and "fixture-private" not in json.dumps(reopened)
    assert reopened["warnings"] == preview["warnings"]
    warnings = {row["external_id"]: row for row in reopened["warnings"] if row["code"] == "EPISODE_MAPPING_REQUIRES_REVIEW"}
    definitions = {row["external_id"]: row["field_report"] for row in reopened["definitions"]}
    for key, field, _, expected, opaque_count in cases:
        assert definitions[key][field]["status"] == "requires_review"
        assert warnings[key]["rules"] == expected
        assert warnings[key]["count"] == len(expected) + opaque_count and warnings[key]["unrecognized_count"] == opaque_count


@pytest.mark.asyncio
async def test_search_import_reports_duplicate_channel_rows_and_disabled_source_additions_from_preview_revision(tmp_path):
    path = tmp_path / "import.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://legacy.test") as client:
        runtime = app.state.media_workflows
        config_url = "/api/media/config"
        config = (await client.get(config_url)).json()["data"]
        existing = {"channel_id": "fixture-private-existing", "access": "private", "name": "fixture-private-name", "enabled": True}
        configured = [{"id": "manual", "enabled": True}, {"id": "pansou", "enabled": False}]
        initialized = await client.patch(
            config_url,
            json={"expected_revision": config["revision"], "patch": {"search": {"sources": configured, "tg": {"channels": [existing]}}}},
            headers={"Idempotency-Key": "initial"},
        )
        assert initialized.status_code == 200
        added = {"channel_id": "fixture-private-added", "access": "private", "name": "fixture-private-new", "enabled": True}
        payload = {
            "source_instance_id": "legacy",
            "search_config": {"sources": ["manual", "pansou", "tg", "hdhive", "tg_public", "https://fixture-private.test/provider"]},
            "tg_channels": [existing, {**existing, "access": "public"}, added, added, {**added, "access": "public"}],
        }
        submitted = await client.post("/api/media/imports/mediahelp/preview", json=payload, headers={"Idempotency-Key": "search-report"})
        assert submitted.status_code == 202
        job_id = submitted.json()["data"]["job_id"]
        assert await runtime.run_once(runtime.jobs.clock())
        url = f"/api/media/imports/{job_id}"
        before = (await client.get(url)).json()["data"]
        stored = await runtime.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='legacy_preview'", (job_id,))
        frozen = json.loads(stored[0])["document"]
        assert canonical_digest(frozen) == before["digest"]
        assert not {"LEGACY_CHANNEL_DUPLICATE", "LEGACY_SOURCE_PLANNED_DISABLED"} & {w["code"] for w in frozen["warnings"]}
        assert "fixture-private" not in (await client.get("/api/media/jobs/" + job_id)).text
        posted = await client.post(
            url + "/commit", json={"expected_revision": before["revision"], "digest": before["digest"]}, headers={"Idempotency-Key": "commit"}
        )
        assert posted.status_code == 202 and await runtime.run_once(runtime.jobs.clock())
        after = (await client.get(config_url)).json()["data"]
        sources = [{"id": s, "enabled": False} for s in ("tg_public", "tg_private", "re0")]
        assert after["values"]["search"]["sources"] == [*configured, *sources]
        channels = after["values"]["search"]["tg"]["channels"]
        assert [(row["channel_id"], row["enabled"]) for row in channels] == [(existing["channel_id"], True), (added["channel_id"], False)]

    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        reopened = pool.submit(read_import_after_restart, path, url).result(timeout=60)
    assert reopened["digest"] == before["digest"] and reopened["warnings"] == before["warnings"]
    warnings = reopened["warnings"]
    assert [(w["channel_row"], w["access"]) for w in warnings if w["code"] == "LEGACY_CHANNEL_DUPLICATE"] == [(1, "private"), (4, "private")]
    assert [w["channel_row"] for w in warnings if w["code"] == "LEGACY_CHANNEL_ACCESS_CONFLICT"] == [2, 5]
    assert [w["channel_row"] for w in warnings if w["code"] == "TELEGRAM_SESSION_REBIND_REQUIRED"] == [3]
    assert [{"id": w["source"], "enabled": w["enabled_on_import"]} for w in warnings if w["code"] == "LEGACY_SOURCE_PLANNED_DISABLED"] == sources
    assert "fixture-private" not in json.dumps(warnings)


@pytest.mark.asyncio
async def test_import_preview_isolates_unknown_strm_fields_and_unproven_artifact_sources(tmp_path):
    path = tmp_path / "import.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive(), allowed_roots=[tmp_path])
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://legacy.test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))).binding_id
        profile = {"cloud_account_id": "old", "root_id": "0", "output_root": str(tmp_path)}
        artifact = {"relative_path": "fixture-private/Film.strm", "binding_id": binding, "file_id": "file-1"}
        unknown = {"https://fixture-private.test/field": "fixture-private-value"}
        payload = {
            "source_instance_id": "legacy",
            "binding_mapping": {"old": binding},
            "native_base_url": "https://player.test",
            "strm_profiles": [
                {**profile, **unknown, "id": "fixture-private-task", "path_mappings": [{"id": "one"}, {"id": "two"}]},
                {**profile, "id": "mixed", "path_mappings": [{"id": "valid", "minFileSize": 17}, {**unknown, "id": "fixture-private-mapping"}]},
                {**profile, "id": "empty", "path_mappings": []},
            ],
            "legacy_playback": {"base_url": "https://old.test/proxy/"},
            "legacy_artifacts": [
                artifact,
                {**artifact, "source_instance_id": "fixture-private-other"},
                {**artifact, "relative_path": "../fixture-private.strm"},
                {**artifact, "relative_path": "fixture-private/Missing.strm", "file_id": None},
                {**artifact, "relative_path": "fixture-private/Ambiguous.strm"},
                {**artifact, "relative_path": "fixture-private/Ambiguous.strm", "file_id": "other-file"},
                {**artifact, "relative_path": "fixture-private/Extra.strm", "url": "https://fixture-private.test/unstated-source"},
                {**artifact, "relative_path": "fixture-private/Digest.strm", "content_sha256": "fixture-private-not-a-digest"},
            ],
        }
        response = await client.post("/api/media/imports/mediahelp/preview", json=payload, headers={"Idempotency-Key": "source-review"})
        assert response.status_code == 202, response.text
        job_id = response.json()["data"]["job_id"]
        assert await runtime.run_once(runtime.jobs.clock())
        url = f"/api/media/imports/{job_id}"
        preview = (await client.get(url)).json()["data"]
        assert [row["external_id"] for row in preview["definitions"]] == ["mixed:valid", "empty:empty"]
        conflicts = preview["conflicts"]
        unknown_profiles = [row for row in conflicts if row["entity_kind"] == "strm_profile" and row["code"] == "LEGACY_FIELDS_UNKNOWN"]
        assert [(row["profile_row"], row.get("mapping_row")) for row in unknown_profiles] == [(1, None), (2, 2)]
        assert [row["artifact_row"] for row in conflicts if row["entity_kind"] == "legacy_artifact" and row["code"] == "LEGACY_FIELDS_UNKNOWN"] == [7]
        assert [(row["artifact_row"], row["field"]) for row in conflicts if row["code"] == "LEGACY_ARTIFACT_UNPROVEN"] == [
            (2, "source_instance_id"),
            (3, "relative_path"),
            (4, "file_id"),
            (5, "relative_path"),
            (6, "relative_path"),
            (8, "content_sha256"),
        ]
        assert "fixture-private" not in json.dumps(preview) and "fixture-private" not in (await client.get("/api/media/jobs/" + job_id)).text
        stored = await runtime.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='legacy_preview'", (job_id,))
        document = json.loads(stored[0])["document"]
        assert document["legacy_artifacts"] == [artifact] and document["legacy_playback"] == payload["legacy_playback"]
        assert preview["digest"] == canonical_digest(document)
        commit = await client.post(
            url + "/commit", json={"expected_revision": preview["revision"], "digest": preview["digest"]}, headers={"Idempotency-Key": "commit"}
        )
        assert commit.status_code == 202 and await runtime.run_once(runtime.jobs.clock())

    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        reopened = pool.submit(read_import_after_restart, path, url).result(timeout=60)
    assert reopened["conflicts"] == conflicts and reopened["digest"] == preview["digest"]
    assert {row["external_id"] for row in reopened["mappings"]} == {"mixed:valid", "empty:empty"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("playback", "field"),
    [
        ({}, "base_url"),
        ({"base_url": "ftp://fixture-private.test"}, "base_url"),
        ({"base_url": "https://[fixture-private"}, "base_url"),
        ({"base_url": "https://old.test", "source_instance_id": "fixture-private-other"}, "source_instance_id"),
        ({"base_url": "https://old.test", "https://fixture-private.test/unknown": "fixture-private"}, None),
        ({"base_url": "https://fixture-private.test", "query_parameters": ["fixture-private"]}, "query_parameters"),
        ({"base_url": "https://fixture-private.test", "query_parameters": {"file_id": "pickcode"}}, "query_parameters"),
    ],
)
async def test_import_preview_reports_unusable_old_playback_without_blocking_other_rows(tmp_path, playback, field):
    path = tmp_path / "import.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive(), allowed_roots=[tmp_path])
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://legacy.test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))).binding_id
        payload = {
            "source_instance_id": "export",
            "binding_mapping": {"old": binding},
            "subscriptions": [{"id": "movie", "media_type": "movie", "tmdb_id": 1, "title": "Film", "cloud_account_id": "old", "root_id": "0"}],
            "legacy_playback": playback,
            "legacy_artifacts": [{"relative_path": "fixture-private.strm", "binding_id": binding, "file_id": "1"}],
        }
        admitted = await client.post("/api/media/imports/mediahelp/preview", json=payload, headers={"Idempotency-Key": "playback-review"})
        assert admitted.status_code == 202, admitted.text
        job_id = admitted.json()["data"]["job_id"]
        assert await runtime.run_once(runtime.jobs.clock())
        preview = (await client.get(f"/api/media/imports/{job_id}")).json()["data"]
        assert preview["can_import"] == 1
        expected = {"code": "LEGACY_ARTIFACT_UNPROVEN", "field": field} if field else {"code": "LEGACY_FIELDS_UNKNOWN"}
        assert preview["conflicts"] == [{"entity_kind": "legacy_playback", **expected}]
        assert "fixture-private" not in json.dumps(preview)


@pytest.mark.asyncio
async def test_preview_reserves_each_subscription_identity_for_one_importable_row(tmp_path):
    path = tmp_path / "import.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://legacy.test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))).binding_id
        base = {"media_type": "movie", "tmdb_id": 1, "title": "Same title", "cloud_account_id": "old", "root_id": "0"}
        payload = {
            "source_instance_id": "legacy",
            "binding_mapping": {"old": binding},
            "subscriptions": [
                {**base, "id": "one"},
                {**base, "id": "duplicate", "title": "Alternate title"},
                {**base, "id": "same-title", "tmdb_id": 2},
                {**base, "id": "variant", "variant": "4k"},
                {**base, "id": "other-target", "root_id": "10"},
                {**base, "id": "invalid-variant", "variant": ["no-name"]},
            ],
        }
        admitted = await client.post("/api/media/imports/mediahelp/preview", json=payload, headers={"Idempotency-Key": "duplicate"})
        assert admitted.status_code == 202, admitted.text
        job_id = admitted.json()["data"]["job_id"]
        assert await runtime.run_once(runtime.jobs.clock())
        url = "/api/media/imports/" + job_id
        preview = (await client.get(url)).json()["data"]
        assert {(row["entity_kind"], row["external_id"], row["code"]) for row in preview["conflicts"]} == {
            ("subscription", "duplicate", "LEGACY_IMPORT_CONFLICT"),
            ("subscription", "invalid-variant", "VALIDATION_ERROR"),
        }
        expected = {"one", "same-title", "variant", "other-target"}
        assert {row["external_id"] for row in preview["definitions"]} == expected
        commit = await client.post(
            url + "/commit", json={"expected_revision": preview["revision"], "digest": preview["digest"]}, headers={"Idempotency-Key": "commit"}
        )
        assert commit.status_code == 202 and await runtime.run_once(runtime.jobs.clock())
        result = (await client.get("/api/media/jobs/" + commit.json()["data"]["job_id"])).json()["data"]
        assert result["state"] == "succeeded" and result["result"]["rejected"] == []
        assert {row["external_id"] for row in (await client.get(url)).json()["data"]["mappings"]} == expected


@pytest.mark.asyncio
async def test_preview_rejects_credential_values_before_persisting_any_job(tmp_path, caplog):
    path = tmp_path / "import.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    marker = "inert-private-fixture"
    inputs = [
        {"access_token": marker},
        {"refreshToken": marker},
        {"base_url": "https://old.test/?API-KEY=" + marker},
        {"base_url": "https://old.test/#access_token=" + marker},
        {"base_url": "https://[old.test/?token=" + marker},
    ]
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://legacy.test") as client:
        for index, playback in enumerate(inputs):
            output = await client.post(
                "/api/media/imports/mediahelp/preview",
                json={"source_instance_id": "legacy", "legacy_playback": playback},
                headers={"Idempotency-Key": f"credentials-{index}"},
            )
            assert 400 <= output.status_code < 500 and output.json()["error"]["code"] == "VALIDATION_ERROR"
            assert marker not in output.text
        count = await app.state.media_workflows.db.fetchone("SELECT count(*) FROM mw_jobs WHERE kind='legacy.preview'")
        assert count[0] == 0 and marker not in caplog.text
