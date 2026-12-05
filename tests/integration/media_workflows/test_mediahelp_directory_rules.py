import pytest

pytestmark = pytest.mark.asyncio
ROOT = "/api/media/organization"


async def write(client, method, path, revision, body, key):
    response = await client.request(method, ROOT + path, json={"expected_revision": revision, **body}, headers={"Idempotency-Key": key})
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def preview(client, media_type, countries, **canonical):
    args = {
        "media_type": media_type,
        "tmdb_id": 42,
        "episodes": [{"season": 1, "episode": 3}] if media_type == "tv" else [],
        "filename": "Source.mkv",
        "canonical": {
            "title": "Dragon",
            "original_title": "The Dragon",
            "year": 2023,
            "genre_ids": [18],
            "original_language": "ja",
            "tmdb_keywords": [{"id": 55, "name": "Martial Arts"}],
            "production_countries" if media_type == "movie" else "origin_countries": countries,
            **canonical,
        },
        "quality": {"resolution": "1080p", "video_codec": "h265", "hdr": "hdr10", "release_source": "web-dl", "audio_codec": "aac"},
    }
    response = await client.post(ROOT + "/preview", json=args)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_legacy_form_roundtrip_runs_both_independent_country_clauses_and_per_type_templates(media_client):
    directories = {
        "华语合作": {
            "path": "合拍",
            "priority": 1.25,
            "media_types": ["tv", "movie"],
            "title_style": "{title} {tmdb-{tmdb_id}}",
            "conditions": {
                "production_countries": "CN,HK,!US",
                "origin_country": "JP,!TW",
                "genre_ids": "18,!16",
                "original_language": "ja,!en",
                "release_year": "2010-2030",
                "title_keyword": "dragon,!kit",
                "tmdb_keyword": "martial arts,55,!anime",
            },
            "rename_templates": {"movie": "movie_detailed", "tv": "drama_custom"},
            "max_file_size_gb": 0,
            "min_file_size_gb": None,
        },
        "后备": {"path": "后备", "media_types": ["movie", "tv"], "priority": 1.25},
    }
    template = {"template_id": "drama_custom", "name": "剧集命名", "media_type": "tv", "file_template": "Custom.{title}.{episode_span}{extension}"}
    await write(media_client, "POST", "/templates", 1, {"template": template}, "custom")
    first = await write(media_client, "PUT", "/legacy-rules", 2, {"tmdbDirectoryConfig": directories}, "save")
    assert first["report"]["warnings"] == []
    form = (await media_client.get(ROOT + "/legacy-rules")).json()["data"]
    assert form["tmdbDirectoryConfig"] == directories
    assert list(form["tmdbDirectoryConfig"]) == list(directories)
    exported = (await media_client.get(ROOT + "/export?format=mediahelp")).json()["data"]["document"]
    assert exported == {"exportTime": "", "version": "1.0", "tmdbDirectoryConfig": directories}
    await write(media_client, "POST", "/import", 3, {"document": exported}, "restore")
    assert (await preview(media_client, "movie", ["CN", "JP"]))["relative_path"] == "合拍/Dragon {tmdb-42}/Dragon.2023.1080p.hdr10.web-dl.h265.aac.mkv"
    assert (await preview(media_client, "tv", ["CN", "JP"]))["relative_path"] == "合拍/Dragon {tmdb-42}/Season 01/Custom.Dragon.S01E03.mkv"
    for countries in (["CN"], ["JP"], ["JP", "CN", "US"], ["JP", "CN", "TW"]):
        assert (await preview(media_client, "movie", countries))["relative_path"].startswith("后备/")
    for changes in ({"genre_ids": [18, 16]}, {"original_language": "en"}, {"year": 2031}, {"title": "Kit"}, {"tmdb_keywords": [{"id": 55, "name": "Anime"}]}):
        assert (await preview(media_client, "tv", ["CN", "JP"], **changes))["relative_path"].startswith("后备/")
    changed_template = {**template, "file_template": "Updated.{title}{extension}"}
    await write(media_client, "PUT", "/templates/drama_custom", 4, {"template": changed_template}, "edit-template")
    assert (await preview(media_client, "tv", ["CN", "JP"]))["relative_path"].endswith("/Updated.Dragon.mkv")
    await write(media_client, "PUT", "/legacy-rules", 5, {"tmdbDirectoryConfig": {"后备": directories["后备"]}}, "remove")
    assert (await media_client.get(ROOT + "/legacy-rules")).json()["data"]["tmdbDirectoryConfig"] == {"后备": directories["后备"]}


async def test_legacy_export_detects_native_edits_and_preserves_imported_template(media_client):
    old = {
        "version": "1.0",
        "exportTime": "2025-01-15",
        "tmdbDirectoryConfig": {"A": {"media_types": ["tv"], "priority": 3.5, "path": "TV", "rename_template": "anime_simple"}},
    }
    imported = await write(media_client, "POST", "/import", 1, {"document": old}, "import")
    assert imported["report"]["warnings"] == []
    exported = (await media_client.get(ROOT + "/export?format=mediahelp")).json()["data"]["document"]
    assert exported == old
    rule = imported["organization"]["rules"][0]
    await write(media_client, "PUT", "/rules/" + rule["rule_id"], 2, {"rule": {**rule, "category_template": "Edited"}}, "edit")
    blocked = await media_client.get(ROOT + "/export?format=mediahelp")
    assert blocked.status_code == 422
    native = (await media_client.get(ROOT + "/export")).json()["data"]["document"]
    assert native["organization"]["rules"][0]["category_template"] == "Edited"


async def test_rule_reference_reports_dynamic_named_templates_and_legacy_field_names(media_client):
    template = {"template_id": "custom_movie", "name": "自定义电影", "media_type": "movie", "file_template": "{original_name}{extension}"}
    await write(media_client, "POST", "/templates", 1, {"template": template}, "create-template")
    reference = (await media_client.get(ROOT + "/reference")).json()["data"]
    assert {"genre_ids", "original_language", "origin_country", "production_countries", "release_year", "title_keyword", "tmdb_keyword"} == set(
        reference["legacy_condition_fields"]
    )
    assert reference["title_styles"]["with_year"] == "{title} ({year})"
    assert {"movie_detailed", "tv_detailed", "anime_simple", "doc_detailed", "custom_movie"} <= set(reference["rule_templates"]["movie"])
    assert "custom_movie" not in reference["rule_templates"]["tv"]


async def test_legacy_form_writes_keep_revision_idempotency_and_atomic_validation(media_client):
    directories = {"甲": {"media_types": ["movie"], "priority": 2, "path": "Movies"}}
    saved = await write(media_client, "PUT", "/legacy-rules", 1, {"tmdbDirectoryConfig": directories}, "save")
    assert await write(media_client, "PUT", "/legacy-rules", 1, {"tmdbDirectoryConfig": directories}, "save") == saved
    stale = await media_client.put(ROOT + "/legacy-rules", json={"expected_revision": 1, "tmdbDirectoryConfig": {}}, headers={"Idempotency-Key": "stale"})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
    invalid = await media_client.put(
        ROOT + "/legacy-rules",
        headers={"Idempotency-Key": "invalid"},
        json={"expected_revision": 2, "tmdbDirectoryConfig": {"甲": {**directories["甲"], "conditions": {"unavailable_field": "x"}}}},
    )
    assert invalid.status_code == 422
    assert (await media_client.get(ROOT + "/legacy-rules")).json()["data"] == {"revision": 2, "tmdbDirectoryConfig": directories}
    exported = (await media_client.get(ROOT + "/export")).json()["data"]["document"]
    await write(media_client, "POST", "/import", 2, {"document": exported}, "native-restore")
    assert (await media_client.get(ROOT + "/legacy-rules")).json()["data"]["tmdbDirectoryConfig"] == directories


async def test_native_rule_can_select_saved_template_and_references_block_deletion(media_client):
    template = {"template_id": "favorite", "name": "电影", "media_type": "movie", "file_template": "{title}.Favorite{extension}"}
    await write(media_client, "POST", "/templates", 1, {"template": template}, "template")
    rule = {"rule_id": "select", "media_type": "movie", "title_template": "{title}", "file_template_id": "favorite"}
    await write(media_client, "PUT", "/rules/select", 2, {"rule": rule}, "select")
    assert (await preview(media_client, "movie", []))["relative_path"] == "Dragon/Dragon.Favorite.mkv"
    blocked = await media_client.delete(ROOT + "/templates/favorite", params={"expected_revision": 3}, headers={"Idempotency-Key": "delete"})
    assert blocked.status_code == 422
    assert (await media_client.get(ROOT + "/templates")).json()["data"]["revision"] == 3


async def test_same_name_native_template_overrides_preset_only_for_its_media_type(media_client):
    template = {"template_id": "movie_simple", "name": "电视剧专用", "media_type": "tv", "file_template": "Custom.{title}{extension}"}
    await write(media_client, "POST", "/templates", 1, {"template": template}, "template")
    directories = {"Both": {"media_types": ["movie", "tv"], "priority": 1, "path": "Library", "rename_template": "movie_simple"}}
    await write(media_client, "PUT", "/legacy-rules", 2, {"tmdbDirectoryConfig": directories}, "rules")
    assert (await preview(media_client, "movie", []))["relative_path"].endswith("/Dragon.2023.mkv")
    assert (await preview(media_client, "tv", []))["relative_path"].endswith("/Custom.Dragon.mkv")
    reference = (await media_client.get(ROOT + "/reference")).json()["data"]
    assert reference["rule_templates"]["tv"].count("movie_simple") == 1


@pytest.mark.parametrize("field", [{"rename_template": "missing-old-name"}, {"rename_templates": {"movie": "missing-old-name"}}])
async def test_unknown_legacy_template_rejects_save_and_import_atomically(media_client, field):
    directories = {"Movie": {"media_types": ["movie"], "priority": 1, "path": "Movie", "rename_template": "movie_simple"}}
    await write(media_client, "PUT", "/legacy-rules", 1, {"tmdbDirectoryConfig": directories}, "initial")
    invalid = {"Bad": {"media_types": ["movie"], "priority": 1, "path": "Bad", **field}}
    for method, path, body in [
        ("PUT", "/legacy-rules", {"tmdbDirectoryConfig": invalid}),
        ("POST", "/import", {"document": {"version": "1.0", "tmdbDirectoryConfig": invalid}}),
    ]:
        response = await media_client.request(
            method,
            ROOT + path,
            json={"expected_revision": 2, **body},
            headers={"Idempotency-Key": method},
        )
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert (await media_client.get(ROOT + "/legacy-rules")).json()["data"] == {"revision": 2, "tmdbDirectoryConfig": directories}


@pytest.mark.parametrize("style", ["{title} ({year:017d})", "{title} [tmdbid={tmdb_id:017d}]"])
async def test_legacy_title_validation_uses_the_runtime_renderer(media_client, style):
    response = await media_client.put(
        ROOT + "/legacy-rules",
        headers={"Idempotency-Key": "unsupported-style"},
        json={"expected_revision": 1, "tmdbDirectoryConfig": {"Bad": {"media_types": ["movie"], "priority": 1, "path": "Movie", "title_style": style}}},
    )
    assert response.status_code == 422, response.text
    assert (await media_client.get(ROOT + "/rules")).json()["data"] == {"revision": 1, "items": []}


@pytest.mark.parametrize(("style", "directory"), [("{title} ({year:05d})", "Dragon (02023)"), ("{title} [tmdbid={tmdb_id:08d}]", "Dragon [tmdbid=00000042]")])
async def test_supported_numeric_title_formats_use_the_same_preview_renderer(media_client, style, directory):
    definitions = {"Movie": {"media_types": ["movie"], "priority": 1, "path": "Movie", "title_style": style}}
    await write(media_client, "PUT", "/legacy-rules", 1, {"tmdbDirectoryConfig": definitions}, "padded-title")
    assert (await media_client.get(ROOT + "/legacy-rules")).json()["data"]["tmdbDirectoryConfig"] == definitions
    assert (await preview(media_client, "movie", ["CN"]))["relative_path"].startswith("Movie/" + directory + "/")


@pytest.mark.parametrize(
    "rule",
    [
        {"title_format": "mediahelp", "title_template": "{title} ({year:017d})"},
        {"title_template": "{title}", "file_template": "../{title}{extension}"},
        {"title_template": "{title}", "category_template": "../Library"},
    ],
)
async def test_generic_config_write_rejects_rules_that_cannot_render(media_client, rule):
    response = await media_client.patch(
        "/api/media/config",
        headers={"Idempotency-Key": "invalid-generic-rule"},
        json={"expected_revision": 1, "patch": {"organization": {"rules": [{"rule_id": "bad", "media_type": "movie", **rule}]}}},
    )
    assert response.status_code == 422, response.text
    assert (await media_client.get(ROOT + "/rules")).json()["data"] == {"revision": 1, "items": []}
