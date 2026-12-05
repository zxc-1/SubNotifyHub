from types import SimpleNamespace

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.tmdb import TmdbAdapter
from integrations.tmdb_gateway import DefaultTmdbGateway

pytestmark = pytest.mark.asyncio
BASE = "/api/media/organization"
MOVIE = {"media_type": "movie", "tmdb_id": 32, "filename": "Original.mkv", "canonical": {"title": "Movie", "year": 2024}}
TV = {**MOVIE, "media_type": "tv", "episodes": [{"season": 1, "episode": 3}]}


async def change(client, method, path, rev, fields=None, *, key=None, status=200):
    body = {"expected_revision": rev, **(fields or {})}
    options = {"params": body} if method == "DELETE" else {"json": body}
    response = await client.request(method, BASE + path, headers={"Idempotency-Key": key or f"{rev}:{path}"}, **options)
    assert response.status_code == status, response.text
    return response.json()["data"] if response.is_success else response.json()["error"]


def template(template_id, media_type, pattern):
    return {"template_id": template_id, "name": template_id.title(), "media_type": media_type, "file_template": pattern}


async def filename(client, source):
    result = await client.post(BASE + "/preview", json=source)
    assert result.status_code == 200, result.text
    return result.json()["data"]["relative_path"].split("/")[-1]


async def test_templates_activation_rule_precedence_history_and_mutation_conflicts(media_client):
    client = media_client
    first = template("primary", "movie", "M.{title}.{year}{extension}")
    second = template("secondary", "movie", "B.{title}{extension}")
    series = template("series", "tv", "Series.{episode_span}{extension}")
    response = await client.get(BASE + "/templates")
    assert response.status_code == 200, response.text
    assert response.json()["data"] == {"revision": 1, "items": []}
    for rev, item in enumerate([first, second, series], start=1):
        await change(client, "POST", "/templates", rev, {"template": item})
    await change(client, "POST", "/templates/primary/activate", 4)
    await change(client, "POST", "/templates/series/activate", 5)
    assert await filename(client, MOVIE) == "M.Movie.2024.mkv"
    assert await filename(client, TV) == "Series.S01E03.mkv"
    preview = await client.post(BASE + "/templates/secondary/preview", json=MOVIE)
    assert preview.status_code == 200, preview.text
    assert preview.json()["data"]["filename"] == "B.Movie.mkv"
    assert (await change(client, "POST", "/templates/secondary/activate", 4, status=409))["code"] == "REVISION_CONFLICT"
    activated = await change(client, "POST", "/templates/secondary/activate", 6)
    assert await change(client, "POST", "/templates/secondary/activate", 6) == activated
    assert await filename(client, MOVIE) == "B.Movie.mkv"
    items = (await client.get(BASE + "/templates")).json()["data"]["items"]
    assert {row["template_id"] for row in items if row["active"]} == {"secondary", "series"}
    rule = {"rule_id": "library", "title_template": "{title}", "category_template": "Shelf"}
    await change(client, "PUT", "/rules/library", 7, {"rule": rule})
    assert await filename(client, MOVIE) == "B.Movie.mkv"
    await change(client, "PUT", "/rules/library", 8, {"rule": {**rule, "file_template": "Rule.{title}{extension}"}})
    assert await filename(client, MOVIE) == "Rule.Movie.mkv"
    updated = {**second, "file_template": "Edited.{title}{extension}"}
    await change(client, "PUT", "/templates/secondary", 9, {"template": updated})
    await change(client, "DELETE", "/templates/secondary", 10)
    assert (await client.get(BASE + "/templates/secondary")).status_code == 404
    history = (await client.get(BASE + "/templates/secondary/history?limit=2")).json()["data"]
    assert [(row["revision"], row["action"]) for row in history["items"]] == [(11, "deleted"), (10, "updated")]
    next_history = (await client.get(BASE + "/templates/secondary/history", params={"before_revision": history["next_revision"]})).json()["data"]
    assert [(row["revision"], row["action"]) for row in next_history["items"]] == [(7, "activated"), (3, "created")]


async def test_invalid_and_duplicate_templates_never_modify_configuration(media_client):
    client = media_client
    for index, invalid in enumerate(["../{title}", "{episode:02d}{extension}", "{title.__class__}", "{}"]):
        item = template("bad", "movie", invalid)
        result = await change(client, "POST", "/templates", 1, {"template": item}, key=str(index), status=422)
        assert result["code"] == "VALIDATION_ERROR"
    item = template("valid", "movie", "{title}{extension}")
    await change(client, "POST", "/templates", 1, {"template": item})
    await change(client, "POST", "/templates", 2, {"template": item}, status=409)
    assert (await client.get(BASE + "/templates")).json()["data"]["revision"] == 2


async def test_generic_config_rejects_unsafe_templates_with_the_same_validation(media_client):
    response = await media_client.patch(
        "/api/media/config",
        json={"expected_revision": 1, "patch": {"organization": {"templates": [template("bad", "movie", "../{title}")]}}},
        headers={"Idempotency-Key": "generic"},
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert (await media_client.get(BASE + "/templates")).json()["data"] == {"revision": 1, "items": []}


class DictionaryHttp:
    def __init__(self):
        self.seen = []
        self.payload = {
            "/genre/movie/list": {"genres": [{"id": 28, "name": "动作"}]},
            "/genre/tv/list": {"genres": [{"id": 18, "name": "剧情"}]},
            "/configuration/languages": [{"iso_639_1": "ja", "english_name": "Japanese", "name": "日本語"}],
            "/configuration/countries": [{"iso_3166_1": "JP", "english_name": "Japan", "native_name": "日本"}],
        }

    async def get(self, url, *, params, timeout):
        self.seen.append((url, params.get("language")))
        return SimpleNamespace(status_code=200, json=lambda strict: self.payload[url])


async def test_fixed_reference_endpoints_keep_catalog_arrays_out_of_ordinary_gateway_requests(media_client):
    http = DictionaryHttp()
    gateway = DefaultTmdbGateway(
        http=http, settings=SimpleNamespace(TMDB_API_KEY="fixture", TMDB_LANGUAGE="zh-CN"), build_api_url=lambda path: path, timeout_s=1
    )
    media_client.runtime.catalog = TmdbAdapter(gateway)
    for path, (key, value) in zip(http.payload, [("movie-genres", 28), ("tv-genres", 18), ("languages", "ja"), ("countries", "JP")], strict=True):
        response = await media_client.get(BASE + "/reference/" + key)
        assert response.status_code == 200, response.text
        assert response.json()["data"]["items"][0]["value"] == value
        assert http.seen[-1] == (path, "zh-CN")
    assert await gateway.get_json("/configuration/countries") is None
    before = list(http.seen)
    assert (await media_client.get(BASE + "/reference/other")).status_code == 422
    with pytest.raises((ValueError, MediaWorkflowError)):
        await gateway.configuration_list("https://outside.invalid")
    assert http.seen == before
    http.payload["/configuration/countries"] = {"success": False}
    failed = await media_client.get(BASE + "/reference/countries")
    assert failed.status_code == 502 and failed.json()["error"]["code"] == "UPSTREAM_ERROR"


async def test_saved_template_is_shared_with_rename_tools_and_execution(media_client):
    item = template("shared", "movie", "{title}.{quality}.{hdr}.{source}.{format}.{audio}.{extension}")
    await change(media_client, "POST", "/templates", 1, {"template": item})
    listed = (await media_client.get("/api/media/rename-tools/templates")).json()["data"]["items"]
    assert any(row["name"] == "shared" and row["enabled"] for row in listed)
    body = {"filenames": ["Original.2024.1080p.HDR.WEB-DL.H264.AAC.mkv"], "template_name": "shared", "custom_title": "Movie"}
    preview = await media_client.post("/api/media/rename-tools/preview", json=body)
    assert preview.status_code == 200, preview.text
    renamed = preview.json()["data"]["items"][0]["renamed"]
    await change(media_client, "POST", "/templates/shared/activate", 2)
    assert await filename(media_client, {**MOVIE, "filename": body["filenames"][0]}) == renamed
    generated = await media_client.post("/api/media/rename-tools/generate", json=body, headers={"Idempotency-Key": "shared-gen"})
    assert generated.status_code == 200 and generated.json()["data"]["items"][0]["renamed"] == renamed


async def test_enabled_templates_are_independent_of_the_default(media_client):
    for revision, name in enumerate(["first", "second"], 1):
        await change(media_client, "POST", "/templates", revision, {"template": template(name, "movie", "{title}{extension}")})
    await change(media_client, "POST", "/templates/first/activate", 3)
    result = await change(media_client, "POST", "/templates/second/disable", 4)
    by_id = {item["template_id"]: item for item in result["organization"]["templates"]}
    assert by_id["first"]["enabled"] and by_id["first"]["active"]
    assert not by_id["second"]["enabled"] and not by_id["second"]["active"]
    visible = (await media_client.get("/api/media/rename-tools/templates?enabled_only=true")).json()["data"]["items"]
    assert "second" not in {item["name"] for item in visible}
    disabled = await media_client.post("/api/media/rename-tools/preview", json={"filenames": ["Movie.mkv"], "template_name": "second"})
    assert disabled.status_code == 422, disabled.text
    await change(media_client, "POST", "/templates/second/enable", 5)
    await change(media_client, "POST", "/templates/first/disable", 6)
    assert await filename(media_client, MOVIE) == "Movie (2024).mkv"


async def test_custom_template_extension_convention_matches_rename_tools(media_client):
    await change(media_client, "POST", "/templates", 1, {"template": template("native", "movie", "{title}{extension}")})
    response = await media_client.post("/api/media/rename-tools/preview", json={"filenames": ["Movie.mkv"], "template_name": "native"})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["items"][0]["renamed"] == "Movie.mkv"


async def test_preset_enable_override_is_shared_and_persistent(media_client):
    await change(media_client, "POST", "/templates/tv_plex/enable", 1)
    options = (await media_client.get("/api/media/rename-tools/templates")).json()["data"]["items"]
    assert next(item for item in options if item["name"] == "tv_plex")["enabled"]
    await change(media_client, "POST", "/templates/tv_plex/disable", 2)
    options = (await media_client.get("/api/media/rename-tools/templates?enabled_only=true")).json()["data"]["items"]
    assert not any(item["name"] == "tv_plex" for item in options)
