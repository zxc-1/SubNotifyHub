import asyncio

import pytest

pytestmark = pytest.mark.asyncio
ROOT = "/api/media/organization"
RULE = {
    "rule_id": "drama",
    "priority": 20,
    "media_type": "tv",
    "category_template": "Drama",
    "title_template": "{title} ({year})",
    "file_template": "{title}.{episode_span}{extension}",
}


async def read(client, path):
    response = await client.get(ROOT + path)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_rule_writes_are_versioned_idempotent_and_visible_to_configuration(media_client):
    client = media_client
    initial = await read(client, "/rules")
    assert initial == {"revision": 1, "items": []}
    payload = {"expected_revision": 1, "rule": RULE}
    one, two = await asyncio.gather(
        client.put(ROOT + "/rules/drama", json=payload, headers={"Idempotency-Key": "drama"}),
        client.put(ROOT + "/rules/another", json={**payload, "rule": {**RULE, "rule_id": "another"}}, headers={"Idempotency-Key": "another"}),
    )
    assert sorted((one.status_code, two.status_code)) == [200, 409]
    name = "drama" if one.status_code == 200 else "another"
    if name == "drama":
        replay = await client.put(ROOT + "/rules/drama", json=payload, headers={"Idempotency-Key": "drama"})
        assert replay.json()["data"] == one.json()["data"]
    current = await read(client, "/rules/" + name)
    stored = (await client.get("/api/media/config")).json()["data"]
    assert current["revision"] == stored["revision"] == 2
    assert current["rule"] == stored["values"]["organization"]["rules"][0]
    removed = await client.delete(ROOT + "/rules/" + name, params={"expected_revision": 2}, headers={"Idempotency-Key": "delete"})
    assert removed.status_code == 200, removed.text
    assert (await read(client, "/rules")) == {"revision": 3, "items": []}
    assert (await client.get(ROOT + "/rules/" + name)).status_code == 404


async def test_legacy_import_normalizes_and_native_export_reimports_atomically(media_client):
    client = media_client
    document = {
        "version": "1.0",
        "exportTime": "",
        "tmdbDirectoryConfig": {
            "Animation": {
                "media_types": ["movie", "tv"],
                "path": "Library/Animation",
                "priority": 1,
                "conditions": {"genre_ids": "16,!99", "production_countries": "JP", "release_year": "2020-2030"},
                "min_file_size_gb": 1.5,
                "title_style": "with_year_tmdbid",
                "rename_templates": {"movie": "movie_simple", "tv": "tv_detailed"},
            },
            "TV": {"media_types": ["tv"], "path": "TV", "priority": 5, "conditions": {}},
        },
    }
    body = {"expected_revision": 1, "document": document}
    response = await client.post(ROOT + "/import", json=body, headers={"Idempotency-Key": "legacy"})
    assert response.status_code == 200, response.text
    imported = response.json()["data"]
    assert imported["revision"] == 2 and imported["report"]["format"] == "mediahelp_tmdb_directory"
    assert imported["report"]["warnings"] == []
    by_type = {rule["media_type"]: rule for rule in imported["organization"]["rules"] if rule["category_template"] == "Library/Animation"}
    assert by_type["movie"]["include"]["production_countries"] == by_type["tv"]["include"]["origin_countries"] == ["JP"]
    assert by_type["movie"]["exclude"]["genre_ids"] == [99]
    assert by_type["tv"]["min_file_bytes"] == 1_610_612_736
    assert by_type["tv"]["title_template"] == "{title} ({year}) [tmdbid={tmdb_id}]"
    assert by_type["tv"]["priority"] > imported["organization"]["rules"][-1]["priority"]

    exported = await read(client, "/export")
    roundtrip = await client.post(ROOT + "/import", json={"expected_revision": 2, "document": exported["document"]}, headers={"Idempotency-Key": "roundtrip"})
    assert roundtrip.status_code == 200, roundtrip.text
    assert roundtrip.json()["data"]["organization"] == imported["organization"]
    document["tmdbDirectoryConfig"]["TV"]["conditions"] = {"release_year": "2030-2020"}
    invalid = await client.post(ROOT + "/import", json={"expected_revision": 3, "document": document}, headers={"Idempotency-Key": "invalid"})
    assert invalid.status_code == 422, invalid.text
    assert (await read(client, "/export"))["document"] == exported["document"]


async def test_dry_run_uses_execution_templates_and_reference_lists_supported_values(media_client):
    client = media_client
    evidence = {
        "media_type": "tv",
        "tmdb_id": 39,
        "episodes": [{"season": 0, "episode": 2}, {"season": 0, "episode": 3}],
        "filename": "original.mkv",
        "size": 400,
        "canonical": {"title": "Example", "year": 2020, "season_years": {"0": 2024}, "genre_ids": [18]},
    }
    body = {
        **evidence,
        "organization": {"year_strategy": "season_year", "season_directory_format": "short_padded", "rules": [RULE]},
        "rename": True,
    }
    result = await client.post(ROOT + "/preview", json=body)
    assert result.status_code == 200, result.text
    preview = result.json()["data"]
    assert preview["rule_id"] == "drama"
    assert preview["relative_path"].startswith("Drama/Example (2024)/S00/Example.S00E02")
    assert await read(client, "/rules") == {"revision": 1, "items": []}
    reference = await read(client, "/reference")
    assert reference["season_directory_formats"] == {
        "season_padded": "Season {season:02d}",
        "season_simple": "Season {season}",
        "chinese_season": "第{season}季",
        "short_padded": "S{season:02d}",
        "chinese_simple": "季{season}",
    }
    assert "tmdb_keywords" in reference["condition_fields"] and "episode_span" in reference["template_fields"]


async def test_rejects_unreachable_rule_ids_and_templates_that_reference_missing_media_fields(media_client):
    for index, rule in enumerate(
        [{**RULE, "rule_id": "movie", "media_type": "movie", "file_template": "{title}.{episode:02d}{extension}"}, {**RULE, "rule_id": "part/another"}],
    ):
        document = {"format": "subnotifyhub_organization", "version": 1, "organization": {"rules": [rule]}}
        result = await media_client.post(ROOT + "/import", json={"expected_revision": 1, "document": document}, headers={"Idempotency-Key": str(index)})
        assert result.status_code == 422 and result.json()["error"]["code"] == "VALIDATION_ERROR", result.text
    assert await read(media_client, "/rules") == {"revision": 1, "items": []}


async def test_legacy_fractional_priorities_keep_old_sort_order_including_ties(media_client):
    dirs = {
        "third": {"media_types": ["movie"], "path": "Third", "priority": 4},
        "first": {"media_types": ["movie"], "path": "First", "priority": 1.25},
        "second": {"media_types": ["movie"], "path": "Second", "priority": 1.25},
    }
    document = {"version": "1.0", "tmdbDirectoryConfig": dirs}
    response = await media_client.post(ROOT + "/import", json={"expected_revision": 1, "document": document}, headers={"Idempotency-Key": "legacy"})
    assert response.status_code == 200, response.text
    args = {"media_type": "movie", "tmdb_id": 34, "filename": "Source.mkv", "canonical": {"title": "Example", "year": 2024}}
    matched = await media_client.post(ROOT + "/preview", json=args)
    assert matched.json()["data"]["relative_path"].startswith("First/")
    reversed_equal = {"version": "1.0", "tmdbDirectoryConfig": {"second": dirs["second"], "first": dirs["first"], "third": dirs["third"]}}
    conflict = await media_client.post(ROOT + "/import", json={"expected_revision": 1, "document": reversed_equal}, headers={"Idempotency-Key": "legacy"})
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT", conflict.text
