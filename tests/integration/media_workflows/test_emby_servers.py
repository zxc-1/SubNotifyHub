"""The native Emby settings belong to the single server configured in the integration settings."""

import httpx
import pytest

from domain.media_workflows.errors import MediaWorkflowError

BASE = "/api/media/emby/server"


def _emby(seen):
    def respond(request):
        host = request.url.host
        seen.append((host, request.url.path, request.headers["X-Emby-Token"]))
        if request.url.path == "/System/Info":
            return httpx.Response(200, json={"Id": host, "ServerName": host})
        if request.url.path == "/Library/Refresh":
            return httpx.Response(204)
        if request.url.path == "/Items/temporarily-unavailable":
            return httpx.Response(503)
        assert request.url.path == "/Items/one"
        return httpx.Response(200, json={"Id": "one", "Name": host + " media", "Type": "Movie", "Path": "/tmp/fake.strm"})

    return respond


async def _save(client, key, revision, **fields):
    response = await client.patch(BASE, headers={"Idempotency-Key": key}, json={"expected_revision": revision, **fields})
    assert response.status_code == 200, response.text
    assert "token" not in response.text
    return response.json()["data"]


@pytest.mark.asyncio
async def test_settings_follow_integration_credentials_without_storing_a_key(media_client, monkeypatch):
    from domain.media_workflows.models import DeliveryEvent
    from integrations.media_workflows.postprocess import EmbyRefreshAdapter

    client, runtime, seen = media_client, media_client.runtime, []
    async with httpx.AsyncClient(transport=httpx.MockTransport(_emby(seen))) as fake:
        import core.http

        async def http_client():
            return fake

        monkeypatch.setattr(core.http, "get_http_client", http_client)
        empty = (await client.get(BASE)).json()["data"]
        assert (empty["configured"], empty["server_id"], empty["revision"], empty["enabled"]) == (False, None, 0, False)
        unconfigured = await client.patch(BASE, headers={"Idempotency-Key": "unconfigured"}, json={"expected_revision": 0, "enabled": True})
        assert unconfigured.status_code == 503 and unconfigured.json()["error"]["code"] == "EMBY_UNCONFIGURED"

        runtime.settings.EMBY_BASE_URL, runtime.settings.EMBY_API_KEY = "http://alpha/", "alpha-token"
        view = await _save(client, "save", 0, enabled=True, events=["playback.start"])
        assert (view["server_id"], view["url"], view["revision"], view["configured"], view["enabled"]) == ("alpha", "http://alpha", 1, True, True)
        assert not await runtime.db.fetchone("SELECT 1 FROM mw_secrets WHERE purpose='emby_api_key'")
        columns = {row[1] for row in await runtime.db.fetchall("PRAGMA table_info(mw_emby_servers)")}
        assert not columns & {"url", "secret_ref", "is_default"}
        assert (await client.post(BASE, headers={"Idempotency-Key": "create"}, json={"name": "x"})).status_code == 405
        assert (await client.request("DELETE", BASE, headers={"Idempotency-Key": "delete"})).status_code == 405

        refresh = EmbyRefreshAdapter(lambda: runtime.settings, http=fake)
        event = DeliveryEvent("event", 1, "emby.refresh", "library:default", None, None, {})
        async with runtime.db.transaction() as tx:
            frozen = await refresh.plan_in(tx, event)
        assert frozen.parts[0].destination == "http://alpha" and "token" not in str(frozen)
        assert (await refresh.send_part(frozen.parts[0])).state == "sent" and seen[-1] == ("alpha", "/Library/Refresh", "alpha-token")

        servers = runtime.emby_servers
        payload = {"Event": "playback.start", "Server": {"Id": "alpha"}, "Item": {"Id": "one"}, "User": {"Name": "Alice"}}
        result = await servers.webhook(payload)
        assert result.content.event == "playback.start" and "alpha media" in result.content.text and "Alice" in result.content.text
        assert "token" not in result.content.model_dump_json()
        assert (await servers.webhook({**payload, "Event": "item.rate"})).content is None
        assert (await servers.webhook({**payload, "Server": {"Id": "unknown"}})).content is None
        observed = []
        with pytest.raises(MediaWorkflowError):
            await servers.webhook({**payload, "Item": {"Id": "temporarily-unavailable"}}, on_known_server=observed.append)
        assert len(observed) == 1

        runtime.settings.EMBY_API_KEY = "alpha-rotated"
        await servers.webhook(payload)
        assert seen[-1] == ("alpha", "/Items/one", "alpha-rotated")
        assert (await refresh.send_part(frozen.parts[0])).code == "EMBY_TARGET_CHANGED"


@pytest.mark.asyncio
async def test_another_integration_server_rebinds_only_on_the_next_save(media_client, monkeypatch):
    client, runtime, seen = media_client, media_client.runtime, []
    async with httpx.AsyncClient(transport=httpx.MockTransport(_emby(seen))) as fake:
        import core.http

        async def http_client():
            return fake

        monkeypatch.setattr(core.http, "get_http_client", http_client)
        runtime.settings.EMBY_BASE_URL, runtime.settings.EMBY_API_KEY = "http://alpha", "alpha-token"
        await _save(client, "alpha", 0, enabled=True, events=["playback.start"], delete_strm=True)
        payload = {"Event": "playback.start", "Server": {"Id": "beta"}, "Item": {"Id": "one"}}

        runtime.settings.EMBY_BASE_URL, runtime.settings.EMBY_API_KEY = "http://beta", "beta-token"
        stale = await client.post(BASE + "/verify", headers={"Idempotency-Key": "verify"}, json={"expected_revision": 1})
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "ACCOUNT_IDENTITY_CHANGED"
        assert (await runtime.emby_servers.webhook(payload)).content is None
        assert (await client.get(BASE)).json()["data"]["server_id"] == "alpha"

        conflict = await client.patch(BASE, headers={"Idempotency-Key": "old"}, json={"expected_revision": 0, "enabled": True})
        assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "REVISION_CONFLICT"
        rebound = await _save(client, "beta", 1, events=["playback.start"])
        assert (rebound["server_id"], rebound["revision"], rebound["enabled"], rebound["delete_strm"]) == ("beta", 2, True, True)
        assert (await runtime.emby_servers.webhook(payload)).content.event == "playback.start"
        assert (await runtime.emby_servers.webhook({**payload, "Server": {"Id": "alpha"}})).content is None
        rows = await runtime.db.fetchall("SELECT server_id,retired FROM mw_emby_servers ORDER BY server_id")
        assert [tuple(row) for row in rows] == [("alpha", 1), ("beta", 0)]

        disabled = await _save(client, "disable", 2, enabled=False)
        assert not disabled["enabled"]
        assert (await runtime.emby_servers.webhook(payload)).content is None
