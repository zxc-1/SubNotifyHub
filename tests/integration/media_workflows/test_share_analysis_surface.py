import pytest

from tests.integration.media_workflows.test_directory_analysis_surface import created, directory, wait_for_result

__all__ = ["directory"]
pytestmark = pytest.mark.asyncio


class Source:
    async def page(self, credential, parent_id, cursor):
        assert credential["receive_code"] == "private-code"
        names = ["Known.Film.2022.mkv", "Known.Film.2022.srt", "Example.S02E03.1080p.mkv", "Unknown.mkv", "Readme.nfo"]
        return [{"id": str(i), "name": name, "is_dir": False, "size": 10 + i} for i, name in enumerate(names, 1)], None, True


async def test_share_uses_all_same_group_episode_observations(directory):
    from types import SimpleNamespace

    from services.media_workflows.library.matcher import MediaMatcher

    async def page(credential, parent_id, cursor):
        return [{"id": str(i), "name": f"Twin.S01E{i:02d}.mkv", "is_dir": False, "size": 10} for i in range(1, 13)], None, True

    async def search(media_type, title, year):
        return [{"id": 20, "name": "Twin"}, {"id": 21, "name": "Twin"}]

    async def details(media_type, identifier):
        return {"id": identifier, "name": "Twin", "seasons": [{"season_number": 1, "episode_count": 6 if identifier == 20 else 12}]}

    async with directory() as (client, runtime, binding):
        runtime.share_workbench.sources = SimpleNamespace(page=page)
        runtime.share_workbench.matcher = MediaMatcher(SimpleNamespace(search=search, details=details))
        job_id = await created(
            client, "/api/media/share-analyses", "group-evidence", {"url": "https://115.com/s/fixture", "binding_id": binding, "mode": "tmdb"}
        )
        await wait_for_result(client, runtime, job_id)
        rows = (await client.get(f"/api/media/share-analyses/{job_id}/files")).json()["data"]["items"]
        assert len(rows) == 12
        assert {(row["decision"], row["tmdb_id"]) for row in rows} == {("auto", 21)}
        assert all("SEASON_CAPACITY_MATCH" in row["reasons"] for row in rows)


@pytest.mark.parametrize("mode", ["single", "mixed", "unknown", "incomplete"])
async def test_normal_native_share_recognition_uses_complete_grouped_analysis(directory, mode):
    from types import SimpleNamespace

    from application.usecases.media_workflows.native_subscription_backend import NativeSubscriptionBackend
    from application.usecases.subscription_entrypoints import library_actor

    async def page(credential, parent_id, cursor):
        names = ["Known.Film.2022.mkv"]
        if mode == "mixed":
            names.append("Possible.Film.2019.mkv")
        if mode == "unknown":
            names.append("Unknown.mkv")
        return [{"id": str(i), "name": name, "is_dir": False, "size": 100} for i, name in enumerate(names, 1)], None, mode != "incomplete"

    async with directory() as (client, runtime, binding):
        runtime.share_workbench.sources = SimpleNamespace(page=page)
        result = await NativeSubscriptionBackend(runtime).recognize_share(library_actor("tg", "2"), "https://115.com/s/fixture")
        assert result["ok"] is (mode == "single")
        if mode == "single":
            assert result["tmdb_id"] == 10
            job_id = await created(
                client, "/api/media/share-analyses", "same-analysis", {"url": "https://115.com/s/fixture", "binding_id": binding, "mode": "tmdb"}
            )
            await wait_for_result(client, runtime, job_id)
            rows = (await client.get(f"/api/media/share-analyses/{job_id}/files")).json()["data"]["items"]
            assert result["tmdb_id"] == rows[0]["tmdb_id"]
        elif mode == "incomplete":
            assert result["reason"] == "share_scan_incomplete" and not result.get("candidates")
        else:
            assert result["reason"] == "need_pick"
            assert {row["tmdb_id"] for row in result["candidates"]} == ({10, 8} if mode == "mixed" else {10})


async def test_native_share_recognition_consumes_explicit_id_and_season(directory):
    from types import SimpleNamespace

    from application.usecases.media_workflows.native_subscription_backend import NativeSubscriptionBackend
    from application.usecases.subscription_entrypoints import library_actor
    from services.media_workflows.library.matcher import MediaMatcher

    async def page(credential, parent_id, cursor):
        return [{"id": "1", "name": "E01.mkv", "is_dir": False, "size": 100}], None, True

    async def details(media_type, identifier):
        assert (media_type, identifier) == ("tv", 21)
        return {"id": identifier, "name": "Example", "seasons": [{"season_number": 0, "episode_count": 1}]}

    async with directory() as (_, runtime, _):
        runtime.share_workbench.sources = SimpleNamespace(page=page)
        runtime.share_workbench.matcher = MediaMatcher(SimpleNamespace(details=details))
        result = await NativeSubscriptionBackend(runtime).recognize_share(
            library_actor("tg", "2"), "https://115.com/s/fixture", tmdb_id=21, season=0, media_type="tv", hint_text="Example"
        )
        assert result["ok"] and (result["tmdb_id"], result["season"], result["media_type"]) == (21, 0, "tv")


async def test_native_confirmation_signature_covers_every_video(directory):
    from types import SimpleNamespace

    from application.usecases.media_workflows.native_subscription_backend import NativeSubscriptionBackend
    from application.usecases.subscription_entrypoints import library_actor

    rows = [
        {"id": "large", "name": "Known.Film.2022.mkv", "is_dir": False, "size": 1000},
        {"id": "small", "name": "Possible.Film.2019.mkv", "is_dir": False, "size": 10},
    ]

    async def page(credential, parent_id, cursor):
        return list(rows), None, True

    async with directory() as (_, runtime, _):
        runtime.share_workbench.sources = SimpleNamespace(page=page)
        backend = NativeSubscriptionBackend(runtime)
        initial = await backend.recognize_share(library_actor("tg", "2"), "https://115.com/s/fixture")
        rows.reverse()
        reordered = await backend.recognize_share(library_actor("tg", "2"), "https://115.com/s/fixture")
        assert reordered["file_sig"] == initial["file_sig"]
        rows[0]["id"] = "replaced-small"
        changed = await backend.recognize_share(library_actor("tg", "2"), "https://115.com/s/fixture")
        assert changed["file_sig"] != initial["file_sig"]
        rows[0]["name"] = "Example.S00E01.mkv"
        renamed = await backend.recognize_share(library_actor("tg", "2"), "https://115.com/s/fixture")
        assert renamed["file_sig"] != changed["file_sig"]


@pytest.mark.parametrize("mapping", [False, True])
@pytest.mark.parametrize("cache", ["none", "valid", "valid_native", "stale", "weak"])
async def test_ambiguous_native_share_keeps_special_season_for_confirmation(directory, mapping, cache):
    from types import SimpleNamespace

    from application.usecases.media_workflows.native_subscription_backend import NativeSubscriptionBackend
    from application.usecases.share_resolver.signatures import compute_share_file_sig
    from application.usecases.subscription_entrypoints import library_actor
    from services.media_workflows.library.matcher import MediaMatcher

    async def page(credential, parent_id, cursor):
        return [{"id": "1", "name": "Twin.S03E01.mkv" if mapping else "Twin.S00E01.mkv", "is_dir": False, "size": 100}], None, True

    async def search(media_type, title, year):
        return [{"id": 21, "name": "Twin"}, {"id": 22, "name": "Twin"}]

    async def details(media_type, identifier):
        return {"id": identifier, "name": "Twin", "seasons": [{"season_number": 0, "episode_count": 2}]}

    async with directory() as (_, runtime, _):
        if mapping:
            async with runtime.db.transaction() as tx:
                await runtime.config.update_in(
                    tx,
                    1,
                    {
                        "season_mappings": [
                            {
                                "tmdb_id": identifier,
                                "title": "Twin",
                                "mappings": [{"resource_season": 3, "resource_episodes_range": [1, 2], "tmdb_season": 0, "tmdb_episodes_range": [1, 2]}],
                            }
                            for identifier in (21, 22)
                        ]
                    },
                    "tester",
                )
        runtime.share_workbench.sources = SimpleNamespace(page=page)
        runtime.share_workbench.matcher = MediaMatcher(SimpleNamespace(search=search, details=details))
        cached = (
            None
            if cache == "none"
            else {
                "tmdb_id": 21,
                "media_type": "tv",
                "strength": "weak" if cache == "weak" else "strong",
                "file_sig": compute_share_file_sig(
                    share_code="fixture", receive_code=None, best={"best_file_id": "9" if cache == "stale" else "1", "best_size": 100, "video_count": 1}
                ),
            }
        )
        if cache == "valid_native":
            initial = await NativeSubscriptionBackend(runtime).recognize_share(library_actor("tg", "2"), "https://115.com/s/fixture")
            cached["file_sig"] = initial["file_sig"]
        result = await NativeSubscriptionBackend(runtime).recognize_share(
            library_actor("tg", "2"), "https://115.com/s/fixture", season=3 if mapping else 0, cached_mapping=cached
        )
        assert result["season"] == 0
        if cache in {"valid", "valid_native"}:
            assert result["ok"] and result["tmdb_id"] == 21 and result["from"] == "cache_verified"
        else:
            assert result["reason"] == "need_pick"
            assert {candidate["season"] for candidate in result["candidates"]} == {0}


async def share(client, runtime, binding):
    runtime.share_workbench.sources = Source()
    job_id = await created(
        client,
        "/api/media/share-analyses",
        "share",
        {
            "url": "https://115.com/s/fixture",
            "password": "private-code",
            "binding_id": binding,
            "mode": "tmdb",
        },
    )
    await wait_for_result(client, runtime, job_id)
    return "/api/media/share-analyses/" + job_id


async def test_share_file_kinds_companions_statistics_and_strict_filters(directory):
    async with directory() as (client, runtime, binding):
        url = await share(client, runtime, binding)
        result = (await client.get(url)).json()["data"]
        summary = result["summary"]
        assert {key: summary.get(key) for key in ("video_count", "subtitle_count", "other_count", "movie_count", "tv_count")} == {
            "video_count": 3,
            "subtitle_count": 1,
            "other_count": 1,
            "movie_count": 1,
            "tv_count": 0,
        }
        assert summary["quality_bytes"]["resolution"]["1080p"] == 13
        all_files = (await client.get(url + "/files")).json()["data"]
        assert all_files["total"] == 5
        video, subtitle, unknown_tv, unknown_movie, other = all_files["items"]
        assert video["kind"] == "video" and video["canonical"]["tmdb_id"] == 10
        assert subtitle["kind"] == "subtitle" and subtitle["companion_entry_key"] == video["entry_key"]
        assert other["kind"] == "other" and other["decision"] == "ignored" and other["tmdb_id"] is None
        filtered = (await client.get(url + "/files", params={"decision": "review", "media_hint": "tv"})).json()["data"]
        assert [entry["entry_key"] for entry in filtered["items"]] == [unknown_tv["entry_key"]]
        assert (await client.get(url + "/files", params={"organization_state": "confirmed"})).json()["data"]["items"] == []
        assert (await client.get(url + "/files", params={"unsupported": "ignored"})).status_code == 422
        assert (await client.get(url + "/files", params={"decision": "garbage"})).status_code == 422


async def test_share_cursor_is_bound_to_filter_kind_and_revision(directory):
    async with directory() as (client, runtime, binding):
        url = await share(client, runtime, binding)
        first = (await client.get(url + "/files", params={"limit": 1})).json()["data"]
        cursor = first["next_cursor"]
        for suffix, params in [("/files", {"title": "Unknown"}), ("/groups", {})]:
            response = await client.get(url + suffix, params={**params, "cursor": cursor})
            assert response.status_code == 422, response.text
        current = (await client.get(url)).json()["data"]
        response = await client.patch(
            url + "/matches/" + first["items"][0]["entry_key"],
            json={
                "expected_revision": current["revision"],
                "decision": "review",
            },
            headers={"Idempotency-Key": "unbind"},
        )
        assert response.status_code == 200, response.text
        assert (await client.get(url + "/files", params={"cursor": cursor})).status_code == 422
        assert (await client.get(url + "/groups", params={"tmdb_id": 10})).json()["data"]["items"] == []


async def test_share_corrections_invalidate_receive_plan_and_reopen_source_without_password(directory):
    async with directory() as (client, runtime, binding):
        url = await share(client, runtime, binding)
        current = (await client.get(url)).json()["data"]
        file = (await client.get(url + "/files", params={"title": "Unknown"})).json()["data"]["items"][0]
        build = await created(
            client,
            url + "/receive-plans",
            "receive",
            {
                "expected_revision": current["revision"],
                "binding_id": binding,
                "target_root_id": "9",
                "selection": {"entry_keys": [file["entry_key"]]},
            },
        )
        plan = (await wait_for_result(client, runtime, build))["plan_id"]
        response = await client.patch(
            url + "/matches",
            json={
                "expected_revision": current["revision"],
                "decision": "manual",
                "title": "新剧",
                "media_type": "tv",
                "selection": {"entry_keys": [file["entry_key"]]},
                "episode_map": {file["entry_key"]: [{"season": 3, "episode": 4}]},
            },
            headers={"Idempotency-Key": "classify"},
        )
        assert response.status_code == 200, response.text
        corrected = response.json()["data"]["items"][0]
        assert (corrected["title"], corrected["media_type"], corrected["tmdb_id"], corrected["decision"]) == ("新剧", "tv", None, "review")
        assert corrected["episodes"] == [{"season": 3, "episode": 4}]
        assert (await client.get("/api/media/plans/" + plan)).json()["data"]["state"] == "stale"
        repeat = await client.patch(
            url + "/matches",
            json={
                "expected_revision": current["revision"],
                "decision": "manual",
                "title": "新剧",
                "media_type": "tv",
                "selection": {"entry_keys": [file["entry_key"]]},
                "episode_map": {file["entry_key"]: [{"season": 3, "episode": 4}]},
            },
            headers={"Idempotency-Key": "classify"},
        )
        assert repeat.json()["data"] == response.json()["data"]
    async with directory() as (client, _, _):
        latest = await client.get("/api/media/share-analyses/latest")
        assert latest.status_code == 200, latest.text
        data = latest.json()["data"]
        assert data["analysis"]["analysis_id"] == url.rsplit("/", 1)[-1]
        assert data["analysis"]["source"] == {
            "provider": "pan115",
            "binding_id": binding,
            "url": "https://115.com/s/fixture",
            "password_configured": True,
            "root_id": "0",
        }
        assert data["organization"]["plan_id"] == plan and data["organization"]["plan_state"] == "stale"
        assert "private-code" not in latest.text and "secret_ref" not in latest.text
        rows = (await client.get(url + "/files", params={"title": "新剧"})).json()["data"]["items"]
        assert rows[0]["episodes"] == [{"season": 3, "episode": 4}]


async def test_share_tmdb_matching_consumes_frozen_season_mapping(directory):
    async with directory() as (client, runtime, binding):
        config = await runtime.config.get()
        response = await client.patch(
            "/api/media/config",
            headers={"Idempotency-Key": "mapping"},
            json={
                "expected_revision": config["revision"],
                "patch": {
                    "season_mappings": [
                        {
                            "tmdb_id": 90,
                            "title": "Example",
                            "mappings": [{"resource_season": 2, "resource_episodes_range": [1, 3], "tmdb_season": 1, "tmdb_episodes_range": [11, 13]}],
                        }
                    ]
                },
            },
        )
        assert response.status_code == 200, response.text

        async def search(media_type, title, year):
            return [{"id": 90, "name": "Example", "first_air_date": "2024-01-01"}] if media_type == "tv" and title == "Example" else []

        async def details(media_type, tmdb_id):
            return {"id": tmdb_id, "name": "Example", "first_air_date": "2024-01-01"}

        runtime.catalog.search = search
        runtime.catalog.details = details
        url = await share(client, runtime, binding)
        files = (await client.get(url + "/files", params={"tmdb_id": 90})).json()["data"]["items"]
        assert len(files) == 1
        assert [(episode["season"], episode["episode"]) for episode in files[0]["episodes"]] == [(1, 13)]


async def test_share_organization_state_changes_invalidate_filtered_cursor_and_selection(directory):
    async with directory() as (client, runtime, binding):
        url = await share(client, runtime, binding)
        current = (await client.get(url)).json()["data"]
        files = (await client.get(url + "/files")).json()["data"]
        selected = files["items"][0]
        build = await created(
            client,
            url + "/receive-plans",
            "receive",
            {
                "expected_revision": current["revision"],
                "binding_id": binding,
                "target_root_id": "9",
                "selection": {"entry_keys": [selected["entry_key"]]},
            },
        )
        plan_id = (await wait_for_result(client, runtime, build))["plan_id"]
        before = (await client.get(url + "/files", params={"organization_state": "pending", "limit": 1})).json()["data"]
        action = (await runtime.plans.actions(plan_id))["items"][0]
        async with runtime.db.transaction() as tx:
            await runtime.plans.action_state_in(tx, plan_id, action["action_id"], "confirmed")
        after = (await client.get(url + "/files", params={"organization_state": "confirmed"})).json()["data"]
        assert [entry["entry_key"] for entry in after["items"]] == [selected["entry_key"]]
        assert after["organization_revision"] != before["organization_revision"]
        stale = await client.get(url + "/files", params={"organization_state": "pending", "cursor": before["next_cursor"]})
        assert stale.status_code == 422
        response = await client.post(
            url + "/receive-plans",
            headers={"Idempotency-Key": "old-selection"},
            json={
                "expected_revision": current["revision"],
                "binding_id": binding,
                "target_root_id": "9",
                "selection": {"filter": {"organization_state": "pending"}, "organization_revision": before["organization_revision"]},
            },
        )
        assert response.status_code == 409 and response.json()["error"]["code"] == "PLAN_STALE"


async def test_share_correction_preserves_other_files_and_rejects_stale_writes(directory):
    async with directory() as (client, runtime, binding):
        url = await share(client, runtime, binding)
        snapshot = (await client.get(url)).json()["data"]
        before = (await client.get(url + "/files")).json()["data"]["items"]
        video, subtitle = before[:2]
        body = {"expected_revision": snapshot["revision"], "decision": "manual", "media_type": "movie", "tmdb_id": 8}
        response = await client.patch(url + "/matches/" + video["entry_key"], json=body, headers={"Idempotency-Key": "correct"})
        assert response.status_code == 200, response.text
        after = (await client.get(url + "/files")).json()["data"]["items"]
        assert [(entry["tmdb_id"], entry["title"]) for entry in after[:2]] == [(8, "Possible Film"), (8, "Possible Film")]
        assert after[1]["companion_entry_key"] == video["entry_key"]
        assert after[2:] == before[2:]
        stale = await client.patch(url + "/matches/" + subtitle["entry_key"], json=body, headers={"Idempotency-Key": "stale"})
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
        assert (await client.get(url + "/files")).json()["data"]["items"] == after


@pytest.mark.parametrize(("decision", "identity"), [("ignored", {}), ("review", {}), ("manual", {"media_type": "movie", "tmdb_id": 10})])
async def test_share_video_correction_preserves_explicit_subtitle_correction(directory, decision, identity):
    async with directory() as (client, runtime, binding):
        url = await share(client, runtime, binding)
        page = (await client.get(url + "/files")).json()["data"]
        video, subtitle = page["items"][:2]
        corrected = await client.patch(
            url + "/matches/" + subtitle["entry_key"],
            json={"expected_revision": page["revision"], "decision": decision, **identity},
            headers={"Idempotency-Key": "subtitle-correction"},
        )
        assert corrected.status_code == 200, corrected.text
        changed = await client.patch(
            url + "/matches",
            json={
                "expected_revision": corrected.json()["data"]["analysis_revision"],
                "selection": {"entry_keys": [video["entry_key"]]},
                "decision": "manual",
                "media_type": "movie",
                "tmdb_id": 8,
            },
            headers={"Idempotency-Key": "video-correction"},
        )
        assert changed.status_code == 200, changed.text
        after = (await client.get(url + "/files")).json()["data"]["items"]
        assert after[0]["tmdb_id"] == 8
        assert after[1]["decision"] == decision
        assert after[1]["tmdb_id"] == identity.get("tmdb_id")


async def test_share_legacy_manifest_gains_kinds_and_subtitle_link_without_requery(directory):
    async with directory() as (client, runtime, binding):
        url = await share(client, runtime, binding)
        analysis_id = url.rsplit("/", 1)[-1]
        import json

        row = await runtime.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='share_manifest'", (analysis_id,))
        manifest = json.loads(row[0])
        fields = {
            "id",
            "parent_id",
            "entry_key",
            "name",
            "relative_path",
            "size",
            "sha1",
            "group_key",
            "title",
            "year",
            "media_type",
            "tmdb_id",
            "episodes",
            "decision",
            "canonical",
            "quality",
        }
        manifest["entries"] = [{key: value for key, value in entry.items() if key in fields} for entry in manifest["entries"]]
        manifest["entries"][-1].update(group_key="movie:10", media_type="movie", tmdb_id=10, canonical=manifest["entries"][0]["canonical"], decision="auto")
        await runtime.db.execute("UPDATE mw_job_steps SET checkpoint_json=? WHERE job_id=? AND step_key='share_manifest'", (json.dumps(manifest), analysis_id))

        async def no_network(*args, **kwargs):
            pytest.fail("reading legacy analysis must use its frozen manifest")

        runtime.catalog.search = no_network
        files = (await client.get(url + "/files")).json()["data"]["items"]
        assert [entry["kind"] for entry in files] == ["video", "subtitle", "video", "video", "other"]
        assert files[1]["companion_entry_key"] == files[0]["entry_key"] and files[1]["tmdb_id"] == 10
        assert files[-1]["decision"] == "ignored"
        assert files[-1]["group_key"] != "movie:10"


async def test_long_valid_filters_produce_reusable_bounded_cursor():
    from services.media_workflows.stores.analysis import _cursor, _encode_cursor

    scope = ["a" * 128, 100, {"title": "剧" * 200, "group_key": "g" * 128, "organization_state": "pending"}, "files", 3]
    cursor = _encode_cursor(scope, "b" * 128)
    assert len(cursor) <= 1024
    assert _cursor(scope, cursor) == "b" * 128
