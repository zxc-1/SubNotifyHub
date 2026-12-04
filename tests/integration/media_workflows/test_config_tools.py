"""Mounted import/export and diagnostic actions against a temporary media database."""

import httpx
import pytest

API = "/api/media/config-tools"


async def post(client, path, body, key):
    result = await client.post(API + path, json=body, headers={"Idempotency-Key": key})
    assert result.status_code == 200, result.text
    return result.json()["data"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("category", "contents"),
    [("channels", b'{"version":"2.0","channels":[{"id":"news","name":"News"}]}'), ("season-mappings", b'{"version":"1.0","mappings":[]}')],
)
async def test_admin_can_upload_and_download_legacy_files_directly(media_client, category, contents):
    path = API + f"/{category}/import-file"
    data = {"expected_revision": "1", "mode": "replace"}
    file = {"file": ("old.json", contents, "application/json")}
    headers = {"Idempotency-Key": "upload"}
    accepted = await media_client.post(path, data=data, files=file, headers=headers)
    assert accepted.status_code == 200, accepted.text
    replay = await media_client.post(path, data=data, files=file, headers=headers)
    assert replay.json()["data"] == accepted.json()["data"]
    export = await media_client.get(API + f"/{category}/export")
    assert "attachment;" in export.headers["Content-Disposition"]
    response = await media_client.post(
        path,
        data={**data, "expected_revision": str(accepted.json()["data"]["revision"])},
        files={"file": ("export.json", export.content, "application/json")},
        headers={"Idempotency-Key": "roundtrip"},
    )
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_channel_v2_replace_merge_and_skip_preserve_order(media_client):
    response = await media_client.get(API + "/channels/export")
    assert response.status_code == 200, response.text
    assert response.json()["version"] == "2.0"
    body = {
        "expected_revision": 1,
        "mode": "replace",
        "document": {
            "version": "2.0",
            "channels": [
                {"id": "b", "name": "Bravo", "sort_order": 8},
                {"id": "a", "name": "Alpha", "sort_order": 2, "cloud_tags": "115, quark", "is_private": True},
            ],
        },
    }
    created = await post(media_client, "/channels/import", body, "replace")
    merged = await post(
        media_client,
        "/channels/import",
        {
            "expected_revision": created["revision"],
            "mode": "merge",
            "skip_existing": False,
            "document": {"channels": [{"id": "b", "name": "Updated"}, {"id": "c", "name": "Charlie"}]},
        },
        "merge",
    )
    unchanged = await post(
        media_client,
        "/channels/import",
        {"expected_revision": merged["revision"], "mode": "merge", "skip_existing": True, "document": {"channels": [{"id": "c", "name": "Ignored"}]}},
        "skip",
    )
    assert unchanged["skipped"] == ["c"]
    export = (await media_client.get(API + "/channels/export")).json()
    assert [(entry["id"], entry["name"], entry["sort_order"]) for entry in export["channels"]] == [("a", "Alpha", 2), ("b", "Updated", 8), ("c", "Charlie", 9)]
    assert export["channels"][0]["cloud_tags"] == ["115", "quark"] and export["channels"][0]["is_private"]


@pytest.mark.asyncio
async def test_season_v1_round_trip_and_atomic_invalid_import(media_client):
    mapping = {
        "tmdb_id": 73,
        "title": "Show",
        "mappings": [{"resource_season": 1, "resource_episodes_range": [1, 2], "tmdb_season": 2, "tmdb_episodes_range": [3, 4]}],
    }
    saved = await post(
        media_client, "/season-mappings/import", {"expected_revision": 1, "mode": "replace", "document": {"version": "1.0", "mappings": [mapping]}}, "map"
    )
    export = (await media_client.get(API + "/season-mappings/export")).json()
    assert export["version"] == "1.0" and export["exportTime"] and export["mappings"][0]["tmdb_id"] == 73
    bad = await media_client.post(
        API + "/season-mappings/import",
        json={"expected_revision": saved["revision"], "mode": "replace", "document": {"mappings": [{**mapping, "tmdb_id": 42}, {**mapping, "tmdb_id": -1}]}},
        headers={"Idempotency-Key": "bad"},
    )
    assert bad.status_code == 422, bad.text
    assert (await media_client.get(API + "/season-mappings/export")).json()["mappings"] == export["mappings"]


@pytest.mark.asyncio
async def test_pansou_and_proxy_use_only_saved_endpoints_with_bounded_results(media_client, monkeypatch):
    from services.media_workflows.stores.config import ConfigStore

    runtime = media_client._transport.app.state.media_workflows
    async with runtime.db.transaction() as tx:
        await ConfigStore(runtime.db).update_in(
            tx,
            1,
            {
                "search": {
                    "tg_private": {"proxy": {"enabled": True, "scheme": "http", "host": "proxy.test", "port": 3128}},
                    "pansou": {"base_url": "https://pansou.test/base"},
                }
            },
            "admin:test",
        )
    seen = []

    async def get(url, *, proxy, **kwargs):
        def respond(request):
            assert request.method == "GET"
            seen.append((str(request.url), proxy.scheme if proxy.enabled else None))
            if proxy.enabled and proxy.scheme == "http":
                return httpx.Response(502)
            if proxy.enabled:
                return httpx.Response(200, content=b"public page")
            return httpx.Response(200, json={"status": "ok", "plugins_enabled": True, "plugin_count": 2, "channels_count": 4})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            return await client.get(url)

    monkeypatch.setattr(runtime, "http_get", get)
    detected = (await media_client.post(API + "/telegram-proxy/detect")).json()["data"]
    assert detected["success"] and detected["protocol"] == "socks5"
    checked = (await media_client.post(API + "/telegram-proxy/test")).json()["data"]
    assert not checked["success"]
    pansou = (await media_client.post(API + "/pansou/test")).json()["data"]
    assert pansou["success"] and pansou["plugin_count"] == 2
    assert seen[-1] == ("https://pansou.test/base/api/health", None)
    assert all(url == "https://t.me/s/nf_share" for url, scheme in seen if scheme)
