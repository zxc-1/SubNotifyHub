"""Name generation persists successful rows independently of previews and configuration."""

import pytest

API = "/api/media/rename-tools"


@pytest.mark.asyncio
async def test_name_history_keeps_the_newest_1000_with_stable_cursor_pages(media_client):
    runtime = media_client._transport.app.state.media_workflows
    await runtime.db.execute(
        """WITH RECURSIVE seq(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM seq WHERE n<1000)
           INSERT INTO mw_rename_history(owner_key,original,renamed,timestamp,media_type)
           SELECT 'library:default','original-' || n,'renamed-' || n,n,'movie' FROM seq"""
    )
    response = await media_client.post(API + "/generate", json={"filenames": ["Latest.mkv"]}, headers={"Idempotency-Key": "new-record"})
    assert response.status_code == 200, response.text
    cursor = None
    seen = []
    while True:
        page = (await media_client.get(API + "/history", params={"limit": 200, **({"before": cursor} if cursor else {})})).json()["data"]
        assert page["total"] == 1000
        seen.extend(row["original"] for row in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == ["Latest.mkv", *[f"original-{n}" for n in range(1000, 1, -1)]]


@pytest.mark.asyncio
async def test_named_generation_history_preview_replay_and_clear(media_client):
    templates = await media_client.get(API + "/templates")
    assert templates.status_code == 200, templates.text
    options = templates.json()["data"]
    assert len([item for item in options["items"] if item["type"] == "preset"]) == 18
    assert {"num:N", "hdr", "episode_title", "group", "language"} <= set(options["variables"])
    body = {"filenames": ["My.Show.S01E02.2160p.HDR.mkv", "My.Show.S01E03.1080p.mkv"], "template_name": "tv_simple", "custom_title": "Example"}
    preview = await media_client.post(API + "/preview", json=body)
    assert preview.status_code == 200, preview.text
    assert [r["renamed"] for r in preview.json()["data"]["items"]] == ["Example.S01E02.mkv", "Example.S01E03.mkv"]
    assert (await media_client.get(API + "/history")).json()["data"]["total"] == 0
    result = await media_client.post(API + "/generate", json=body, headers={"Idempotency-Key": "generate"})
    assert result.status_code == 200, result.text
    replay = await media_client.post(API + "/generate", json=body, headers={"Idempotency-Key": "generate"})
    assert replay.json()["data"] == result.json()["data"]
    history = (await media_client.get(API + "/history")).json()["data"]
    assert history["total"] == 2
    first = next(row for row in history["items"] if row["episode"] == 2)
    assert (first["original"], first["renamed"], first["media_type"], first["title"], first["season"]) == (
        body["filenames"][0],
        "Example.S01E02.mkv",
        "tv",
        "Example",
        1,
    )
    assert first["timestamp"] > 0
    deleted = await media_client.delete(API + "/history", headers={"Idempotency-Key": "clear"})
    assert deleted.status_code == 200 and deleted.json()["data"]["deleted"] == 2
    assert (await media_client.get(API + "/history")).json()["data"]["total"] == 0
    assert (await media_client.get(API + "/templates")).json()["data"] == options


@pytest.mark.asyncio
async def test_custom_generation_supports_legacy_variables_and_preserves_only_successes(media_client):
    body = {
        "filenames": ["Series 12 S01E03.mkv", "nonnumeric.mkv", "test." + "x" * 250],
        "custom_title": "Series",
        "custom_template": "{title}.{num:2}.{extension}",
    }
    result = await media_client.post(API + "/generate", json=body, headers={"Idempotency-Key": "custom"})
    assert result.status_code == 200, result.text
    data = result.json()["data"]
    assert data["success_count"] == 2 and data["failed_count"] == 1
    assert data["items"][0]["renamed"] == "Series.01.mkv"
    assert data["items"][1]["renamed"] == "Series.mkv"
    assert (await media_client.get(API + "/history")).json()["data"]["total"] == 2
