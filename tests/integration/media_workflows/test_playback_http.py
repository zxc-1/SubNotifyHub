import asyncio
from contextlib import nullcontext
from time import monotonic
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from starlette.requests import ClientDisconnect

from domain.media_workflows.models import CloudEntry, CommandContext, JobCommand, PlaybackTarget
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.secrets import SecretsStore
from services.media_workflows.stores.strm import StrmStore
from services.media_workflows.strm.grants import GrantService

pytestmark = pytest.mark.asyncio


class Stream(httpx.AsyncByteStream):
    def __init__(self, content):
        self.content = content
        self.closed = self.read = False

    async def __aiter__(self):
        self.read = True
        yield self.content

    async def aclose(self):
        self.closed = True


@pytest_asyncio.fixture
async def player(tmp_path, monkeypatch):
    from api.media_playback import router
    from crawler import public_host_guard
    from integrations.media_workflows.playback_http import PlaybackHttp
    from services.media_workflows.strm.playback import PlaybackService

    state = SimpleNamespace(requires_cookie=False, redirect=None, requests=[], streams=[], identities=[], fail=False)

    async def dns(host, port):
        return ["8.8.8.8"]

    monkeypatch.setattr(public_host_guard, "resolve_host", dns)

    class Drive:
        async def verify_binding(self, binding_id):
            state.identities.append(binding_id)
            return "same-account"

        async def stat(self, binding_id, file_id):
            return CloudEntry(binding_id, file_id, "root", "film.mkv", False, 4, None, "pick", None)

        async def resolve_playback(self, binding_id, file_id, user_agent):
            headers = {"Cookie": "UID=session-cookie"} if state.requires_cookie else {}
            return PlaybackTarget(getattr(state, "url", "https://files.115.com/media?shortlived=signature"), headers, None, state.requires_cookie, False)

    async def upstream(request):
        state.requests.append(request)
        if state.fail:
            raise httpx.ReadTimeout("upstream")
        host = request.headers["host"]
        if state.redirect and host == "files.115.com":
            return httpx.Response(302, headers={"Location": state.redirect})
        content = getattr(state, "content", b"data")
        status = 200
        headers = {"Content-Type": "video/mp4", "Accept-Ranges": "bytes", "Set-Cookie": "untrusted"}
        if request.headers.get("Range") == "bytes=1-2":
            status, content = 206, b"at"
            headers["Content-Range"] = "bytes 1-2/4"
        elif request.headers.get("Range") == "bytes=8-9":
            status, content = 416, b""
            headers["Content-Range"] = "bytes */4"
        if not getattr(state, "unknown_length", False):
            headers["Content-Length"] = str(len(content))
        stream = Stream(content)
        state.streams.append(stream)
        return httpx.Response(status, headers=headers, stream=stream)

    path = tmp_path / "media.db"
    await apply_migrations(path)
    db = await Db.open(path)
    http_client = httpx.AsyncClient(transport=public_host_guard.PublicHostTransport(httpx.MockTransport(upstream)))
    try:
        jobs = JobStore(db)
        job = await jobs.create(JobCommand("strm.generate", "p", "k", {}, 1, "library:default", CommandContext("actor", "system", "r", "t", "native:i")))
        async with db.transaction() as tx:
            await tx.execute("INSERT INTO mw_bindings VALUES('b','pan115','same-account','ref',1,'verified',1,1)")
            await tx.execute("INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,verified_at_ms) VALUES('b','f','root','film',0,4,1)")
            await tx.execute(
                """INSERT INTO mw_strm_profiles(profile_id,name,binding_id,cloud_root_id,output_root,mode,options_json,created_at_ms,updated_at_ms)
                   VALUES('p','p','b','root','/tmp','raw','{}',1,1)"""
            )
            await tx.execute("INSERT INTO mw_job_steps(job_id,step_key,ordinal,state,updated_at_ms) VALUES(?,'write',0,'confirmed',1)", (job.job_id,))
            await tx.execute("INSERT INTO mw_operation_receipts VALUES('o',?,'write','write_strm','b','confirmed','digest','{}','{}',1)", (job.job_id,))
            await tx.execute(
                """INSERT INTO mw_artifacts(artifact_id,profile_id,binding_id,file_id,relative_path,absolute_path,path_key,content_sha256,state,operation_key)
                   VALUES('a','p','b','f','film.strm','/tmp/film.strm','film','digest','committed','o')"""
            )
        grants = GrantService(db, SecretsStore(db, MediaSecretVault.initialize(path)))
        state.grant_id, state.token = await grants.issue("a")
        state.params = {"grant": state.grant_id, "token": state.token}
        state.grants = grants
        state.playback = PlaybackService(grants, StrmStore(db), Drive(), PlaybackHttp(client=http_client), max_streams=1)
        app = FastAPI()
        app.state.media_workflows = SimpleNamespace(ready=True, playback=state.playback, grants=grants, db=db, secrets=grants.secrets, jobs=jobs)
        app.include_router(router)
        state.app = app
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://player") as client:
            state.client = client
            yield state
    finally:
        await http_client.aclose()
        await db.close()


def private_response(response):
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"].replace(" ", "") == "private,no-store"


async def test_115_download_cannot_forward_its_cookie_to_another_providers_initial_host(player):
    player.requires_cookie = True
    player.url = "https://drive.quark.cn/file"
    response = await player.client.get("/media/play/a", params=player.params)
    assert response.status_code == 503
    assert player.requests == []


@pytest.mark.parametrize("method", ["GET", "HEAD"])
async def test_redirect_requires_current_grant_and_committed_file(player, method):
    response = await player.client.request(method, "/media/play/a", params=player.params)
    assert response.status_code == 302
    assert response.headers["location"].startswith("https://files.115.com/")
    private_response(response)
    assert player.identities == ["b"]
    await player.grants.revoke("a")
    denied = await player.client.request(method, "/media/play/a", params=player.params)
    assert denied.status_code == 403 and "session-cookie" not in denied.text and player.token not in denied.text
    private_response(denied)
    assert player.identities == ["b"]


@pytest.mark.parametrize(
    ("method", "requested", "expected", "data"),
    [
        ("GET", None, 200, b"data"),
        ("GET", "bytes=1-2", 206, b"at"),
        ("GET", "bytes=8-9", 416, b""),
        ("HEAD", None, 200, b""),
        ("HEAD", "bytes=1-2", 206, b""),
        ("HEAD", "bytes=8-9", 416, b""),
    ],
)
async def test_stream_headers_range_and_head(player, method, requested, expected, data):
    player.requires_cookie = True
    headers = {"Referer": "https://player/media/play/a?token=private", "Cookie": "caller=bad", "Authorization": "Bearer bad", "If-None-Match": "tag"}
    if requested:
        headers["Range"] = requested
    result = await player.client.request(method, "/media/play/a", params=player.params, headers=headers)
    assert (result.status_code, result.content) == (expected, data)
    private_response(result)
    assert "set-cookie" not in result.headers
    req = player.requests[0]
    assert req.url.host == "8.8.8.8" and req.extensions["sni_hostname"] == "files.115.com"
    assert req.headers["cookie"] == "UID=session-cookie" and req.headers["If-None-Match"] == "tag"
    assert "authorization" not in req.headers and "referer" not in req.headers
    if requested:
        assert req.headers["Range"] == requested and "content-range" in result.headers
    assert player.streams[0].closed and (method != "HEAD" or not player.streams[0].read)


async def test_unknown_length_head_preserves_absence(player):
    player.requires_cookie = player.unknown_length = True
    result = await player.client.head("/media/play/a", params=player.params)
    assert result.status_code == 200 and not result.content and "content-length" not in result.headers


async def test_concurrent_gets_share_the_total_playback_bandwidth(player):
    player.requires_cookie = True
    player.content = b"m" * 1024
    bytes_per_second = 2048
    player.playback.configure(max_streams=2, max_total_bytes_per_second=bytes_per_second)
    started = monotonic()
    responses = await asyncio.gather(*(player.client.get("/media/play/a", params=player.params) for _ in range(2)))
    elapsed = monotonic() - started
    assert [(response.status_code, response.content) for response in responses] == [(200, player.content)] * 2
    assert elapsed >= 2 * len(player.content) / bytes_per_second - 0.05
    assert len(player.streams) == 2 and all(stream.closed for stream in player.streams)


async def test_redirect_header_isolation_timeouts_and_capacity(player):
    player.requires_cookie = True
    player.redirect = "https://other.example/video"
    r = await player.client.get("/media/play/a", params=player.params)
    assert r.status_code == 200
    assert "Cookie" not in player.requests[-1].headers
    player.redirect = "https://127.0.0.1/video"
    private = await player.client.get("/media/play/a", params=player.params)
    assert private.status_code == 503
    private_response(private)
    multi = await player.client.get("/media/play/a", params=player.params, headers={"Range": "bytes=0-1,2-3"})
    assert multi.status_code == 416
    private_response(multi)
    player.fail = True
    assert (await player.client.get("/media/play/a", params=player.params)).status_code == 503
    player.fail = False
    player.redirect = None
    async with player.playback.stream_slot():
        limited = await player.client.get("/media/play/a", params=player.params)
        assert limited.status_code == 429
    assert (await player.client.get("/media/play/a", params=player.params)).status_code == 200


@pytest.mark.parametrize("spec_version", ["2.3", "2.4"])
async def test_disconnected_player_closes_upstream_and_releases_only_slot(player, spec_version):
    player.requires_cookie = True
    chunk = b"x" * (64 * 1024)
    player.content = chunk * 2
    first_chunk = asyncio.Event()
    received = []
    statuses = []

    async def receive():
        await first_chunk.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            statuses.append(message["status"])
            return
        if received:
            raise OSError("disconnected client")
        received.append(message["body"])
        first_chunk.set()
        if spec_version == "2.3":
            # The ASGI 2.3 disconnect listener cancels this pending send.
            await asyncio.Event().wait()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": spec_version},
        "method": "GET",
        "scheme": "https",
        "path": "/media/play/a",
        "query_string": str(httpx.QueryParams(player.params)).encode("ascii"),
        "headers": [],
    }
    async with asyncio.timeout(5):
        with pytest.raises(ClientDisconnect) if spec_version == "2.4" else nullcontext():
            await player.app(scope, receive, send)
    assert statuses == [200] and received == [chunk]
    assert len(player.streams) == 1 and player.streams[0].closed
    resumed = await player.client.get("/media/play/a", params=player.params)
    assert (resumed.status_code, resumed.content) == (200, player.content)
    assert len(player.streams) == 2 and player.streams[1].closed
