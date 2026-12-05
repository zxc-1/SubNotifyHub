import pytest

from tests.integration.media_workflows.test_cloud_accounts import ROOT, RapidCredentials, create, integration, sdk

__all__ = ["integration", "sdk"]


@pytest.mark.asyncio
async def test_per_provider_defaults_and_retire_account_with_dependencies(media_client, integration, sdk):
    client = media_client
    integration.CLOUD115_COOKIE = "11:one"
    first = await create(client, "first")
    # Pointing CLOUD115_COOKIE at another 115 user leaves the old account in place beside the new one.
    integration.CLOUD115_COOKIE = "22:two"
    second = await create(client, "second")
    assert first["is_default"] and not second["is_default"]
    a, b = first["binding_id"], second["binding_id"]
    select = await client.post(ROOT + "/" + b + "/set-default", headers={"Idempotency-Key": "select"}, json={"expected_revision": 1})
    assert select.status_code == 200, select.text
    assert (await client.get(ROOT + "/" + a)).json()["data"]["is_default"] is False
    assert (await client.runtime.library.verified_default_binding()).binding_id == b
    sub = await client.post(
        "/api/media/subscriptions",
        headers={"Idempotency-Key": "sub"},
        json={"media_type": "movie", "tmdb_id": 618, "title": "Film", "lifecycle": "paused", "target": {"binding_id": b, "root_id": "0"}},
    )
    assert sub.status_code == 201, sub.text
    usage = (await client.get(ROOT + "/" + b + "/usage")).json()["data"]
    assert {x["kind"] for x in usage["items"]} == {"subscription"}
    rev = select.json()["data"]["revision"]
    blocked = await client.delete(ROOT + "/" + b, headers={"Idempotency-Key": "del"}, params={"expected_revision": rev})
    assert blocked.status_code == 409
    result = await client.delete(ROOT + "/" + b, headers={"Idempotency-Key": "del-force"}, params={"expected_revision": rev, "force": "true"})
    assert result.status_code == 200, result.text
    assert (await client.get(ROOT + "/" + b)).status_code == 404
    successor = (await client.get(ROOT + "/" + a)).json()["data"]
    assert successor["is_default"] and successor["revision"] == 3
    assert (await client.runtime.library.binding(b)).state == "retired"
    assert not await client.runtime.db.fetchone("SELECT 1 FROM mw_secrets WHERE owner_ref=?", (b,))
    integration.CLOUD115_COOKIE = "22:rotated"
    again = await create(client, "new")
    assert again["binding_id"] == b and again["revision"] > rev and not again["is_default"]


@pytest.mark.asyncio
async def test_non_115_account_does_not_advertise_115_receive(media_client):
    class Provider:
        def __init__(self, *args):
            pass

        async def probe(self):
            return "cloud189-account"

        async def close(self):
            pass

    media_client.runtime.drive.credentials = RapidCredentials(cloud189={"session_key": "test", "session_secret": "fixture", "temp_dir_id": "1"})
    media_client.runtime.drive.cloud_factory = Provider
    await create(media_client, "cloud", provider="cloud189")
    capabilities = await media_client.runtime.capabilities()
    features = capabilities["features"]
    assert features["directory_scan"]["available"] and not features["acquisition"]["pan115_receive"]["available"]
    assert features["acquisition"]["native_receive"]["available"] and "cloud189" in capabilities["source_providers"]
