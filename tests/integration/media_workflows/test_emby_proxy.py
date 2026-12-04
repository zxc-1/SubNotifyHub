"""Explicit Emby proxy instances preserve upstream authorization and managed playback."""

import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from tests.integration.media_workflows.test_emby_deletion_recovery import deletion_system

__all__ = ["deletion_system"]
pytestmark = pytest.mark.asyncio


async def configure(system, port=8091, key="proxy-port"):
    server = await system.client.get("/api/media/emby/server")
    result = await system.client.patch(
        "/api/media/emby/server",
        headers={"Idempotency-Key": key},
        json={"expected_revision": server.json()["data"]["revision"], "proxy_port": port},
    )
    assert result.status_code == 200, result.text
    return result.json()["data"]


async def test_proxy_port_contract(deletion_system):
    system = deletion_system
    server = await configure(system)
    assert server["proxy_port"] == 8091 and server["restart_required"] and not server["proxy_running"]
    for port in (0, 1023, 65536):
        response = await system.client.patch(
            "/api/media/emby/server",
            headers={"Idempotency-Key": "bad-" + str(port)},
            json={"expected_revision": server["revision"], "proxy_port": port},
        )
        assert response.status_code == 422, response.text

    cleared = await configure(system, None, "clear-proxy")
    assert cleared["proxy_port"] is None and not cleared["restart_required"]


@asynccontextmanager
async def running_proxy(system, *, ws_connect=None, source_path=None):
    from api.media_emby_proxy import create_emby_proxy_app

    await configure(system)
    seen = []

    def respond(request):
        seen.append(request)
        path = source_path if source_path is not None else str(system.output / "Film.strm")
        if request.url.path == "/Items/one":
            if request.headers.get("X-Emby-Token") != "client-token":
                return httpx.Response(401)
            return httpx.Response(
                200,
                json={
                    "Id": "one",
                    "Path": path,
                    "MediaSources": [{"Id": "source-one", "Path": path, "Container": "mkv"}],
                },
            )
        if request.url.path == "/Items/one/PlaybackInfo":
            if request.headers.get("X-Emby-Token") != "client-token":
                return httpx.Response(401)
            return httpx.Response(
                200,
                json={
                    "MediaSources": [
                        {
                            "Id": "source-one",
                            "Path": path,
                            "Container": "mkv",
                            "SupportsDirectStream": False,
                            "SupportsTranscoding": True,
                            "DirectStreamUrl": "/Videos/one/original.mkv?MediaSourceId=source-one",
                        }
                    ]
                },
            )
        if request.url.path.startswith("/Videos/") and not request.headers.get("X-Emby-Token"):
            return httpx.Response(401, content=b"client authentication required")
        return httpx.Response(
            206, headers={"Content-Range": "bytes 3-5/10", "Accept-Ranges": "bytes", "ETag": "fixture", "Connection": "keep-alive"}, content=b"456"
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as upstream:
        app = create_emby_proxy_app(system.runtime, "fixture", http=upstream, websocket_connect=ws_connect)
        with patch("crawler.public_host_guard.resolve_host", AsyncMock(return_value=["8.8.8.8"])):
            async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://proxy") as client:
                yield client, seen, app


async def test_explicit_instance_reports_config_fingerprint_without_changing_server_revision(deletion_system):
    system = deletion_system
    async with running_proxy(system):
        current = (await system.client.get("/api/media/emby/server")).json()["data"]
        assert current["proxy_running"] and not current["restart_required"]
        revision = current["revision"]
        await asyncio.sleep(0)
        assert (await system.client.get("/api/media/emby/server")).json()["data"]["revision"] == revision
        # The listener froze the integration URL and key, so rotating the key needs a restart but no new revision.
        system.runtime.settings.EMBY_API_KEY = "rotated-key"
        rotated = (await system.client.get("/api/media/emby/server")).json()["data"]
        assert rotated["restart_required"] and rotated["revision"] == revision
        system.runtime.settings.EMBY_API_KEY = "fixture-only"
        assert not (await system.client.get("/api/media/emby/server")).json()["data"]["restart_required"]
        changed = await configure(system, 8092, "change-port")
        assert changed["proxy_running"] and changed["restart_required"]
    stopped = (await system.client.get("/api/media/emby/server")).json()["data"]
    assert not stopped["proxy_running"] and stopped["restart_required"]


async def test_transparent_http_preserves_method_query_range_and_upstream_errors(deletion_system):
    async with running_proxy(deletion_system) as (client, seen, _):
        response = await client.get("/emby/Images/one?tag=a&tag=b", headers={"Range": "bytes=3-5", "X-Emby-Token": "client-token"})
        assert response.status_code == 206 and response.content == b"456"
        assert response.headers["Content-Range"] == "bytes 3-5/10"
        assert seen[-1].url.path == "/Images/one" and seen[-1].url.params.get_list("tag") == ["a", "b"]
        assert seen[-1].headers["Range"] == "bytes=3-5"
        assert seen[-1].headers["X-Emby-Token"] == "client-token"
        assert "connection" not in response.headers
        head = await client.head("/Videos/one/stream.mkv", headers={"X-Emby-Token": "client-token"})
        assert head.status_code == 206 and head.content == b"" and seen[-1].method == "HEAD"
        denied = await client.get("/Videos/one/stream.mkv")
        assert denied.status_code == 401 and denied.content == b"client authentication required"
        assert not seen[-1].headers.get("X-Emby-Token")
        assert all(request.headers.get("X-Emby-Token") != "fixture-only" for request in seen)


async def test_authorized_managed_stream_redirects_and_playback_info_points_to_proxy(deletion_system):
    system = deletion_system
    async with running_proxy(system) as (client, seen, _):
        response = await client.get("/Videos/one/stream.mkv?MediaSourceId=source-one", headers={"X-Emby-Token": "client-token"})
        assert response.status_code == 302, response.text
        assert response.headers["Location"] == "https://cdn.example.test/media"
        assert seen[-1].url.path == "/Items/one"
        assert (await system.runtime.db.fetchone("SELECT item_id FROM mw_emby_items"))[0] == "one"
        info = await client.post("/Items/one/PlaybackInfo", json={"UserId": "user"}, headers={"X-Emby-Token": "client-token"})
        source = info.json()["MediaSources"][0]
        assert source["SupportsDirectStream"] is True and source["SupportsDirectPlay"] is True and source["SupportsTranscoding"] is False
        assert "/Videos/one/stream.mkv" in source["DirectStreamUrl"]
        unknown_source = await client.get("/Videos/one/stream.mkv?MediaSourceId=wrong", headers={"X-Emby-Token": "client-token"})
        assert unknown_source.status_code == 206
        transcode = await client.get("/Videos/one/master.m3u8", headers={"X-Emby-Token": "client-token"})
        assert transcode.status_code == 206 and seen[-1].url.path.endswith("master.m3u8")


async def test_websocket_proxy_relays_text_bytes_query_and_client_credentials(deletion_system):
    calls, outgoing = [], asyncio.Queue()

    class Connection:
        subprotocol = "emby"

        async def send(self, value):
            await outgoing.put(value)

        def __aiter__(self):
            return self

        async def __anext__(self):
            return await outgoing.get()

    @asynccontextmanager
    async def connect(url, **kwargs):
        calls.append((url, kwargs))
        yield Connection()

    async with running_proxy(deletion_system, ws_connect=connect) as (_, _, app):
        incoming, sent = asyncio.Queue(), asyncio.Queue()
        await incoming.put({"type": "websocket.connect"})
        scope = {
            "type": "websocket",
            "asgi": {"version": "3.0"},
            "scheme": "ws",
            "path": "/emby/socket",
            "raw_path": b"/emby/socket",
            "query_string": b"api_key=client-token&tag=a&tag=b",
            "headers": [(b"x-emby-token", b"client-token")],
            "client": ("127.0.0.1", 1000),
            "server": ("proxy", 8091),
            "subprotocols": ["emby"],
            "root_path": "",
        }
        task = asyncio.create_task(app(scope, incoming.get, sent.put))
        accepted = await asyncio.wait_for(sent.get(), 2)
        assert accepted["type"] == "websocket.accept" and accepted["subprotocol"] == "emby"
        for field, value in (("text", "hello"), ("bytes", b"binary")):
            await incoming.put({"type": "websocket.receive", field: value})
            response = await asyncio.wait_for(sent.get(), 2)
            assert response[field] == value
        await incoming.put({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(task, 2)
        url, options = calls[0]
        assert url == "ws://fixture/socket?api_key=client-token&tag=a&tag=b"
        assert dict(options["additional_headers"])["x-emby-token"] == "client-token"
        assert options["proxy"] is None


async def test_cli_help_and_configuration_errors_do_not_bind_a_listener(deletion_system, monkeypatch, capsys):
    from tools.media_emby_proxy import main

    with pytest.raises(SystemExit) as help_exit:
        main(["--help"])
    assert help_exit.value.code == 0
    assert "--server-id" in capsys.readouterr().out
    started = []
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: started.append((args, kwargs)))
    assert main(["--server-id", "unknown", "--db", deletion_system.runtime.settings.MEDIA_WORKFLOWS_DB_PATH]) == 1
    assert started == []


async def test_upstream_set_cookie_is_never_inherited_by_another_client(deletion_system):
    from api.media_emby_proxy import create_emby_proxy_app

    system = deletion_system
    await configure(system)
    seen = []

    def respond(request):
        seen.append(request.headers.get("cookie"))
        headers = {"Set-Cookie": "fixture-session=first-session; Path=/"} if len(seen) == 1 else {}
        return httpx.Response(200, headers=headers)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as upstream:
        app = create_emby_proxy_app(system.runtime, "fixture", http=upstream)
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://proxy") as client:
            response = await client.get("/Users/one")
            assert "fixture-session" in response.headers["set-cookie"]
            client.cookies.clear()
            await client.get("/Users/two")
    assert seen == [None, None]


@pytest.mark.parametrize("tamper", [False, True])
async def test_native_url_from_upstream_obeys_frozen_strm_parameters(deletion_system, tamper):
    system = deletion_system
    source = (system.output / "Film.strm").read_text().strip()
    if tamper:
        source += "&fileId=other-file"
    async with running_proxy(system, source_path=source) as (client, seen, _):
        response = await client.get(
            "/Videos/one/stream.mkv?MediaSourceId=source-one&UserId=member&DeviceId=device&foo=bar",
            headers={"X-Emby-Token": "client-token"},
        )
        if tamper:
            assert response.status_code == 206
            assert seen[-1].url.params["foo"] == "bar"
        else:
            assert response.status_code == 302
            assert response.headers["Location"] == "https://cdn.example.test/media"
            assert seen[-1].url.path == "/Items/one"
