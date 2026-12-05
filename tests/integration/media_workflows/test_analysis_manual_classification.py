import pytest

from domain.media_workflows.library import CloudEntry
from tests.integration.media_workflows.test_directory_analysis_surface import directory, start_analysis

__all__ = ["directory"]
pytestmark = pytest.mark.asyncio


async def test_unbound_manual_classification_keeps_title_type_and_episodes_pending_review(directory):
    async with directory() as (client, runtime, binding):
        url = await start_analysis(client, runtime, binding)
        files = (await client.get(url + "/files")).json()["data"]["items"]
        target = next(item for item in files if item["file_id"] == "4")
        body = {
            "expected_revision": target["revision"],
            "decision": "manual",
            "title": "手工剧名",
            "media_type": "tv",
            "episodes": [{"season": 2, "episode": 3}],
        }
        response = await client.patch(url + "/matches/" + target["match_id"], json=body, headers={"Idempotency-Key": "classify"})
        assert response.status_code == 200, response.text
        item = response.json()["data"]
        assert (item["decision"], item["media_type"], item["tmdb_id"]) == ("review", "tv", None)
        assert item["media_hint"] == "tv"
        assert item["evidence"]["canonical"] is None
        assert item["evidence"]["manual_identity"]["title"] == "手工剧名"
        assert item["evidence"]["original"] == target["evidence"]["original"]
        assert item["episodes"] == body["episodes"]
        groups = (await client.get(url + "/groups", params={"decision": "review", "media_hint": "tv", "title": "手工剧名"})).json()["data"]
        assert groups["total"] == 1
        assert groups["items"][0]["title"] == "手工剧名"
        assert groups["items"][0]["seasons"] == [2]
        confirmed = await client.post(url + "/confirm", json={"expected_revision": item["analysis_revision"]}, headers={"Idempotency-Key": "confirm"})
        assert confirmed.status_code == 200
        inventory = await runtime.db.fetchone("SELECT count(*) FROM mw_episode_files WHERE binding_id=? AND file_id=?", (binding, "4"))
        assert inventory[0] == 0
        replay = await client.patch(url + "/matches/" + target["match_id"], json=body, headers={"Idempotency-Key": "classify"})
        assert replay.json()["data"] == response.json()["data"]
    async with directory() as (client, _, _):
        restored = (await client.get(url + "/files", params={"title": "手工剧名"})).json()["data"]["items"]
        assert restored[0]["evidence"]["manual_identity"]["title"] == "手工剧名"


async def test_batch_unbound_classification_skips_files_with_empty_episode_assignment(directory):
    async with directory() as (client, runtime, binding):
        url = await start_analysis(client, runtime, binding)
        files = (await client.get(url + "/files")).json()["data"]
        selected = [item for item in files["items"] if item["file_id"] in {"1", "2"}]
        first, unchanged = selected
        response = await client.patch(
            url + "/matches",
            headers={"Idempotency-Key": "batch-classify"},
            json={
                "expected_revision": files["revision"],
                "decision": "manual",
                "title": "手工剧名",
                "media_type": "tv",
                "selection": {"match_ids": [item["match_id"] for item in selected]},
                "episode_map": {first["match_id"]: [{"season": 1, "episode": 7}], unchanged["match_id"]: []},
            },
        )
        assert response.status_code == 200, response.text
        updated = response.json()["data"]["items"]
        assert len(updated) == 1 and updated[0]["match_id"] == first["match_id"]
        current = (await client.get(url + "/files")).json()["data"]["items"]
        assert next(item for item in current if item["match_id"] == unchanged["match_id"]) == unchanged


async def test_correcting_video_identity_updates_companion_subtitle_in_same_revision(directory):
    async with directory() as (client, runtime, binding):
        runtime.drive.add(CloudEntry(binding, "subtitle", "0", "Known.Film.2022.srt", False, 4, None, None, None))
        url = await start_analysis(client, runtime, binding)
        files = (await client.get(url + "/files", params={"tmdb_id": 10})).json()["data"]["items"]
        video = next(item for item in files if item["file_id"] == "6")
        subtitle = next(item for item in files if item["file_id"] == "subtitle")
        assert subtitle["evidence"]["companion_match_id"] == video["match_id"]
        response = await client.patch(
            url + "/matches/" + video["match_id"], headers={"Idempotency-Key": "unbind"}, json={"expected_revision": video["revision"], "decision": "review"}
        )
        assert response.status_code == 200, response.text
        assert (await client.get(url + "/groups", params={"tmdb_id": 10})).json()["data"]["items"] == []
        current = (await client.get(url + "/files")).json()["data"]["items"]
        linked = next(item for item in current if item["file_id"] == "subtitle")
        assert linked["tmdb_id"] is None and linked["decision"] == "review"
        assert linked["revision"] == subtitle["revision"] + 1
        assert linked["evidence"]["companion_match_id"] == video["match_id"]


async def test_summary_counts_file_kinds_media_groups_and_quality_bytes(directory):
    async with directory() as (client, runtime, binding):
        runtime.drive.add(CloudEntry(binding, "subtitle", "0", "Known.Film.2022.srt", False, 4, None, None, None))
        url = await start_analysis(client, runtime, binding)
        summary = (await client.get(url)).json()["data"]["summary"]
        assert {key: summary.get(key) for key in ("video_count", "subtitle_count", "other_count", "movie_count", "tv_count", "directory_count")} == {
            "video_count": 5,
            "subtitle_count": 1,
            "other_count": 1,
            "movie_count": 1,
            "tv_count": 0,
            "directory_count": 1,
        }
        assert summary["video_bytes"] == 50 and summary["subtitle_bytes"] == 4
        assert summary["quality_bytes"]["resolution"]["1080p"] == 10
        page = (await client.get(url + "/files", params={"limit": 2})).json()["data"]
        assert page["total"] == 7 and len(page["items"]) == 2


async def test_batch_video_and_subtitle_correction_increments_each_file_once(directory):
    async with directory() as (client, runtime, binding):
        runtime.drive.add(CloudEntry(binding, "subtitle", "0", "Known.Film.2022.srt", False, 4, None, None, None))
        url = await start_analysis(client, runtime, binding)
        before = (await client.get(url + "/files", params={"tmdb_id": 10})).json()["data"]
        response = await client.patch(
            url + "/matches",
            headers={"Idempotency-Key": "unbind-group"},
            json={
                "expected_revision": before["revision"],
                "decision": "review",
                "selection": {"group_keys": ["movie:10"]},
            },
        )
        assert response.status_code == 200, response.text
        after = {entry["match_id"]: entry for entry in (await client.get(url + "/files")).json()["data"]["items"]}
        for entry in before["items"]:
            assert after[entry["match_id"]]["revision"] == entry["revision"] + 1
        assert all(after[entry["match_id"]]["revision"] == entry["revision"] for entry in response.json()["data"]["items"])


async def test_media_groups_expose_episode_and_quality_totals(directory):
    async with directory() as (client, runtime, binding):
        url = await start_analysis(client, runtime, binding)
        groups = (await client.get(url + "/groups", params={"tmdb_id": 10})).json()["data"]
        group = groups["items"][0]
        assert group.get("episode_count") == 0
        assert group.get("quality_distributions") == {"resolution": {"unknown": 1}, "hdr": {"unknown": 1}, "video_codec": {"unknown": 1}}
        assert group.get("quality_bytes", {}).get("resolution") == {"unknown": 10}
        assert group.get("source_directories_truncated") is False


async def test_existing_analysis_summary_is_projected_without_rewriting_saved_analysis(directory):
    import json

    async with directory() as (client, runtime, binding):
        url = await start_analysis(client, runtime, binding)
        analysis_id = url.rsplit("/", 1)[-1]
        original = await runtime.db.fetchone("SELECT summary_json FROM mw_analyses WHERE analysis_id=?", (analysis_id,))
        old = json.loads(original[0])
        for field in (
            "video_count",
            "subtitle_count",
            "other_count",
            "movie_count",
            "tv_count",
            "directory_count",
            "video_bytes",
            "subtitle_bytes",
            "quality_bytes",
        ):
            old.pop(field, None)
        encoded = json.dumps(old)
        await runtime.db.execute("UPDATE mw_analyses SET summary_json=? WHERE analysis_id=?", (encoded, analysis_id))
        response = await client.get(url)
        assert response.status_code == 200, response.text
        assert response.json()["data"]["summary"].get("video_count") == 5
        assert response.json()["data"]["summary"].get("quality_bytes", {}).get("resolution", {}).get("2160p") == 10
        assert (await runtime.db.fetchone("SELECT summary_json FROM mw_analyses WHERE analysis_id=?", (analysis_id,)))[0] == encoded


async def test_catalog_correction_changes_media_hint_and_companion_episode_group(directory):
    async with directory() as (client, runtime, binding):
        runtime.drive.add(CloudEntry(binding, "subtitle", "0", "Known.Film.2022.srt", False, 4, None, None, None))
        url = await start_analysis(client, runtime, binding)
        video = next(entry for entry in (await client.get(url + "/files")).json()["data"]["items"] if entry["file_id"] == "6")

        async def details(media_type, tmdb_id):
            assert media_type == "tv" and tmdb_id == 90
            return {"id": 90, "name": "Correct Series", "first_air_date": "2024-01-01"}

        runtime.catalog.details = details
        response = await client.patch(
            url + "/matches/" + video["match_id"],
            json={
                "expected_revision": video["revision"],
                "decision": "manual",
                "media_type": "tv",
                "tmdb_id": 90,
                "episodes": [{"season": 1, "episode": 3}],
            },
            headers={"Idempotency-Key": "change-type"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["data"]["media_hint"] == "tv"
        rows = (await client.get(url + "/files", params={"media_hint": "tv", "tmdb_id": 90})).json()["data"]["items"]
        assert {row["file_id"] for row in rows} == {"6", "subtitle"}
        assert all(row["episodes"] == [{"season": 1, "episode": 3}] for row in rows)
