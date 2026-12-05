"""A fixed Emby upstream with client-authorized managed-media acceleration."""

import asyncio
import json
import re
from contextlib import suppress
from urllib.parse import quote, urlencode, urlsplit
from uuid import uuid4

import httpx
from starlette.datastructures import QueryParams
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.websockets import WebSocketDisconnect, WebSocketState

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.emby_remote import proxy_fingerprint, server_identity, valid_id
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.strm.url_parameters import validate_request

_HOP_HEADERS = frozenset({"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade"})
_STREAM = re.compile(r"^(?:Videos|Audio)/(?P<item>[^/]+)/(?:stream|original)(?:\.[^/]+)?$|^Items/(?P<download>[^/]+)/Download$", re.IGNORECASE)
_PLAYBACK = re.compile(r"^Items/(?P<item>[^/]+)/PlaybackInfo$", re.IGNORECASE)


def _headers(headers, *, websocket=False):
    excluded = set(_HOP_HEADERS)
    excluded.update(part.strip().lower() for part in headers.get("connection", "").split(","))
    excluded.add("host")
    if websocket:
        excluded.update({"sec-websocket-key", "sec-websocket-version", "sec-websocket-extensions", "sec-websocket-protocol", "origin", "user-agent"})
    return [(key.decode("latin-1"), value.decode("latin-1")) for key, value in headers.raw if key.decode("latin-1").lower() not in excluded]


def _authenticated(request):
    return any(request.headers.get(key) for key in ("authorization", "x-emby-token", "x-mediabrowser-token", "x-emby-authorization")) or any(
        request.query_params.get(key) for key in ("api_key", "ApiKey", "X-Emby-Token", "AccessToken")
    )


def _media_sources(item):
    sources = item.get("MediaSources")
    return [source for source in sources if isinstance(source, dict)] if isinstance(sources, list) else []


async def _relay_to_remote(socket, remote):
    while True:
        message = await socket.receive()
        if message["type"] == "websocket.disconnect":
            return
        await remote.send(message.get("text") if message.get("text") is not None else message["bytes"])


async def _relay_to_client(socket, remote):
    async for message in remote:
        if isinstance(message, bytes):
            await socket.send_bytes(message)
        else:
            await socket.send_text(message)


async def _close_relays(socket, relays):
    for task in relays:
        task.cancel()
    if relays:
        await asyncio.gather(*relays, return_exceptions=True)
    if socket.client_state != WebSocketState.DISCONNECTED and socket.application_state != WebSocketState.DISCONNECTED:
        await socket.close(code=1000)


class _UpstreamResponse(StreamingResponse):
    def __init__(self, response, body):
        self.upstream = response
        super().__init__(body, status_code=response.status_code)
        self.raw_headers = [(key.encode("latin-1"), value.encode("latin-1")) for key, value in _headers(response.headers)]

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self.upstream.aclose()


class EmbyProxy:
    def __init__(self, runtime, server_id, *, play, http=None, websocket_connect=None, listen_host="127.0.0.1", listen_port=None):
        """``play(request, artifact_id)`` serves one managed artifact; the HTTP layer passes its playback handler."""
        self.runtime, self.server_id = runtime, server_id
        self.play = play
        self.http, self.websocket_connect = http, websocket_connect
        self.listen_host, self.listen_port = listen_host, listen_port
        self.instance_id = "emby_proxy_" + uuid4().hex
        self.row = None
        self.endpoint = self.fingerprint = None
        self.heartbeat_task = None
        self.owns_http = http is None

    async def start(self):
        self.runtime.require_ready()
        servers = self.runtime.emby_servers
        self.row = dict(await servers.row(self.server_id))
        port = json.loads(self.row["policy_json"]).get("proxy_port")
        if not self.row["enabled"] or port is None or self.listen_port is not None and self.listen_port != port:
            raise MediaWorkflowError("INVALID_STATE", "请选择已启用且配置了匹配代理端口的 Emby 服务器")
        self.listen_port = port
        endpoint = servers.endpoint()
        if await server_identity(endpoint.url, endpoint.api_key) != self.server_id:
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "Emby 服务器身份已改变")
        # Freeze the upstream so a changed integration URL or key stops this listener instead of redirecting it.
        self.endpoint, self.fingerprint = endpoint, proxy_fingerprint(self.row, endpoint.fingerprint)
        if self.owns_http:
            self.http = httpx.AsyncClient(timeout=httpx.Timeout(30, read=None), follow_redirects=False, trust_env=False)
        now = wall_time_ms()
        await self.runtime.db.execute(
            """INSERT INTO mw_emby_proxy_instances(instance_id,server_id,config_fingerprint,listen_host,listen_port,started_at_ms,heartbeat_at_ms)
               VALUES(?,?,?,?,?,?,?)""",
            (self.instance_id, self.server_id, self.fingerprint, self.listen_host, port, now, now),
        )
        self.heartbeat_task = asyncio.create_task(self._heartbeat())

    async def _heartbeat(self):
        while True:
            await asyncio.sleep(30)
            await self.runtime.db.execute(
                "UPDATE mw_emby_proxy_instances SET heartbeat_at_ms=? WHERE instance_id=? AND stopped_at_ms IS NULL", (wall_time_ms(), self.instance_id)
            )

    async def stop(self):
        if self.heartbeat_task:
            self.heartbeat_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.heartbeat_task
        if self.row:
            await self.runtime.db.execute("UPDATE mw_emby_proxy_instances SET stopped_at_ms=? WHERE instance_id=?", (wall_time_ms(), self.instance_id))
        if self.owns_http and self.http:
            await self.http.aclose()

    async def _available(self):
        try:
            row = await self.runtime.emby_servers.row(self.server_id)
            endpoint = self.runtime.emby_servers.endpoint()
        except MediaWorkflowError:
            return False
        # A disabled or replaced upstream cannot continue using the old listener.
        return bool(row["enabled"] and endpoint.fingerprint == self.endpoint.fingerprint)

    def _url(self, path, query=b""):
        base = self.endpoint.url.rstrip("/") + "/" + quote(path.lstrip("/"), safe="/!$&'()*+,;=:@-._~")
        return httpx.URL(base).copy_with(query=query)

    async def _forward(self, request, path):
        upstream = await self.http.send(
            httpx.Request(request.method, self._url(path, request.scope["query_string"]), headers=_headers(request.headers), content=await request.body()),
            stream=True,
            auth=None,
            follow_redirects=False,
        )
        if request.method == "HEAD" or upstream.status_code in {204, 304}:
            headers = _headers(upstream.headers)
            await upstream.aclose()
            response = Response(status_code=upstream.status_code)
            response.raw_headers = [(key.encode("latin-1"), value.encode("latin-1")) for key, value in headers]
            return response
        body = upstream.aiter_bytes() if upstream.is_stream_consumed else upstream.aiter_raw()
        return _UpstreamResponse(upstream, body)

    async def _item(self, request, item_id):
        if not valid_id(item_id):
            return None
        query = list(request.query_params.multi_items()) + [("Fields", "Path,MediaSources")]
        ignored = {"range", "content-length", "content-type", "if-range", "if-none-match", "if-modified-since", "if-match", "if-unmodified-since"}
        headers = [(key, value) for key, value in _headers(request.headers) if key.lower() not in ignored]
        response = await self.http.send(
            httpx.Request("GET", self._url("Items/" + item_id, urlencode(query).encode()), headers=headers), auth=None, follow_redirects=False
        )
        try:
            if response.status_code != 200:
                return None
            try:
                data = response.json()
            except ValueError:
                return None
            if not isinstance(data, dict) or str(data.get("Id")) != item_id:
                return None
            async with self.runtime.db.transaction() as tx:
                current = await self.runtime.emby_servers.row(self.server_id, tx=tx)
                if self.runtime.emby_servers.proxy_fingerprint(current) == self.fingerprint:
                    await self.runtime.emby_servers.observe_item_in(tx, self.server_id, data)
            return data
        finally:
            await response.aclose()

    async def _managed(self, path):
        if not isinstance(path, str):
            return None
        row = await self.runtime.db.fetchone(
            """SELECT a.artifact_id,g.grant_id,g.secret_ref FROM mw_artifacts a JOIN mw_operation_receipts r USING(operation_key)
               JOIN mw_playback_grants g USING(artifact_id)
               WHERE a.absolute_path=? AND a.state='committed' AND r.state='confirmed' AND g.revoked_at_ms IS NULL
               AND (g.expires_at_ms IS NULL OR g.expires_at_ms>?) ORDER BY g.created_at_ms DESC,g.grant_id DESC LIMIT 1""",
            (path, self.runtime.jobs.clock()),
        )
        if row:
            secret = await self.runtime.secrets.get(row["secret_ref"], purpose="playback_grant", owner_ref=row["artifact_id"], now_ms=self.runtime.jobs.clock())
            return row["artifact_id"], row["grant_id"], secret["token"]
        parsed = urlsplit(path)
        if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password or parsed.fragment:
            return None
        match = re.search(r"/media/play/([a-zA-Z0-9_-]+)$", parsed.path)
        if not match:
            return None
        fields = QueryParams(parsed.query)
        grant, token = fields.get("grant"), fields.get("token")
        if not grant or not token or max(len(grant), len(token)) > 256:
            return None
        artifact_id = match[1]
        try:
            await validate_request(self.runtime, artifact_id, grant, token, fields)
        except MediaWorkflowError:
            return None
        return artifact_id, grant, token

    @staticmethod
    def _source(item, request):
        sources = _media_sources(item)
        source_id = request.query_params.get("MediaSourceId") or request.query_params.get("mediaSourceId")
        etag = request.query_params.get("ETag") or request.query_params.get("Tag")
        if source_id:
            sources = [source for source in sources if source.get("Id") in {source_id, source_id.removeprefix("mediasource_")}]
        if etag:
            sources = [source for source in sources if source.get("ETag") == etag]
        if source_id or etag:
            return sources[0].get("Path") if len(sources) == 1 else None
        return sources[0].get("Path") if len(sources) == 1 else item.get("Path")

    async def _stream(self, request, item_id):
        item = await self._item(request, item_id)
        managed = await self._managed(self._source(item, request)) if item else None
        if not managed:
            return None
        artifact, grant, token = managed
        query = {"grant": grant, "token": token}
        for key, names in (("user_id", ("user_id", "UserId", "userId")), ("device_id", ("device_id", "DeviceId", "deviceId"))):
            if value := next((request.query_params[name] for name in names if name in request.query_params), None):
                query[key] = value
        scope = {**request.scope, "query_string": urlencode(query).encode()}
        return await self.play(Request(scope, request.receive), artifact)

    async def _playback_info(self, request, path, item_id):
        response = await self.http.send(
            httpx.Request(request.method, self._url(path, request.scope["query_string"]), headers=_headers(request.headers), content=await request.body()),
            auth=None,
            follow_redirects=False,
        )
        try:
            headers = [(k, v) for k, v in _headers(response.headers) if k.lower() not in {"content-length", "content-encoding"}]
            body = response.content
            if response.status_code == 200 and _authenticated(request) and "json" in response.headers.get("content-type", ""):
                try:
                    data = response.json()
                except ValueError:
                    data = None
                item = await self._item(request, item_id)
                if isinstance(data, dict) and item:
                    changed = False
                    known = [(src.get("Id"), src.get("Path")) for src in _media_sources(item)]
                    if not known and isinstance(item.get("Path"), str):
                        known.append((None, item["Path"]))
                    for source in _media_sources(data):
                        if str(source.get("Container") or "").lower() in {"hls", "m3u8", "m3u"}:
                            continue
                        if (source.get("Id"), source.get("Path")) not in known or not await self._managed(source.get("Path")):
                            continue
                        source.update(SupportsDirectPlay=True, SupportsDirectStream=True, SupportsTranscoding=False)
                        query = list(request.query_params.multi_items())
                        if source.get("Id"):
                            query = [(k, v) for k, v in query if k.lower() != "mediasourceid"] + [("MediaSourceId", source["Id"])]
                        source["DirectStreamUrl"] = "/Videos/" + item_id + "/stream.mkv" + ("?" + urlencode(query) if query else "")
                        changed = True
                    if changed:
                        body = json.dumps(data, ensure_ascii=False).encode()
            result = Response(body, status_code=response.status_code)
            result.raw_headers = [(k.encode("latin-1"), v.encode("latin-1")) for k, v in headers] + [(b"content-length", str(len(body)).encode())]
            return result
        finally:
            await response.aclose()

    async def handle(self, request, path):
        if not await self._available():
            return Response(status_code=503)
        path = path.removeprefix("emby/")
        try:
            if match := _PLAYBACK.fullmatch(path):
                if request.method in {"GET", "POST"}:
                    return await self._playback_info(request, path, match["item"])
            transcode = any(key.casefold() in {"transcodesessionid", "transcodereasons"} for key in request.query_params)
            if request.method == "GET" and not transcode and _authenticated(request) and (match := _STREAM.fullmatch(path)):
                accelerated = await self._stream(request, match["item"] or match["download"])
                if accelerated is not None:
                    return accelerated
            return await self._forward(request, path)
        except (httpx.HTTPError, MediaWorkflowError, ValueError):
            return Response(status_code=502)

    async def websocket(self, socket, path):
        if not await self._available():
            await socket.close(code=1013)
            return
        from websockets.exceptions import WebSocketException

        connector = self._websocket_connector()
        target = str(self._url(path.removeprefix("emby/"), socket.scope["query_string"]))
        target = re.sub(r"^http", "ws", target)
        relays = []
        try:
            async with connector(
                target,
                additional_headers=_headers(socket.headers, websocket=True),
                proxy=None,
                origin=socket.headers.get("origin"),
                user_agent_header=socket.headers.get("user-agent"),
                subprotocols=socket.scope.get("subprotocols") or None,
            ) as remote:
                await socket.accept(subprotocol=remote.subprotocol)
                relays = [asyncio.create_task(_relay_to_remote(socket, remote)), asyncio.create_task(_relay_to_client(socket, remote))]
                completed, _ = await asyncio.wait(relays, return_when=asyncio.FIRST_COMPLETED)
                for task in completed:
                    task.result()
        except (OSError, WebSocketDisconnect, WebSocketException):
            if socket.client_state != WebSocketState.DISCONNECTED:
                await socket.close(code=1011)
        finally:
            await _close_relays(socket, relays)

    def _websocket_connector(self):
        from websockets.asyncio.client import connect

        class FixedUpstreamConnect(connect):
            def process_redirect(self, exc):
                return exc

        return self.websocket_connect or FixedUpstreamConnect
