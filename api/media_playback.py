from contextlib import AsyncExitStack

from fastapi import APIRouter, Request
from starlette.responses import RedirectResponse, Response, StreamingResponse

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.playback_http import RESPONSE_HEADERS, validate_range
from services.media_workflows.strm.playback import select_playback_mode
from services.media_workflows.strm.url_parameters import validate_request

router = APIRouter()
_PRIVATE = {"Cache-Control": "private,no-store", "Referrer-Policy": "no-referrer"}


class _PlaybackResponse(StreamingResponse):
    def __init__(self, *args, resources: AsyncExitStack, **kwargs):
        super().__init__(*args, **kwargs)
        self.resources = resources

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self.resources.aclose()


_PLAYBACK_PARAMETERS = [
    {
        "name": "grant",
        "in": "query",
        "required": True,
        "description": "Opaque playback grant written into the managed STRM file.",
        "schema": {"type": "string", "maxLength": 256},
    },
    {
        "name": "token",
        "in": "query",
        "required": True,
        "description": "Private playback token written into the managed STRM file.",
        "schema": {"type": "string", "maxLength": 256},
    },
    {
        "name": "Range",
        "in": "header",
        "required": False,
        "description": "A single HTTP byte range. Multiple ranges are rejected.",
        "schema": {"type": "string"},
    },
]


def _playback_responses(*, head: bool) -> dict:
    private = {
        "Cache-Control": {"schema": {"type": "string", "const": "private,no-store"}},
        "Referrer-Policy": {"schema": {"type": "string", "const": "no-referrer"}},
    }
    media = {
        **private,
        "Content-Type": {"schema": {"type": "string"}},
        "Content-Length": {"schema": {"type": "integer", "minimum": 0}},
        "Accept-Ranges": {"schema": {"type": "string"}},
        "ETag": {"schema": {"type": "string"}},
        "Last-Modified": {"schema": {"type": "string"}},
    }
    range_headers = {**media, "Content-Range": {"schema": {"type": "string"}}}
    binary = {} if head else {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}
    return {
        200: {"description": "Media headers." if head else "Complete media stream. Content-Type follows the upstream media.", "headers": media, **binary},
        206: {"description": "Headers for the requested byte range." if head else "Partial media stream.", "headers": range_headers, **binary},
        302: {
            "description": "Temporary redirect to the media.",
            "headers": {**private, "Location": {"schema": {"type": "string", "format": "uri"}}},
        },
        304: {"description": "Upstream media was not modified.", "headers": media},
        403: {"description": "The playback grant or token is missing, invalid, or revoked. Empty body.", "headers": private},
        412: {"description": "An upstream request precondition failed.", "headers": media, **binary},
        416: {"description": "Invalid or unsatisfiable single byte range. A local rejection has an empty body.", "headers": range_headers, **binary},
        429: {
            "description": "The playback stream limit was reached. Empty body.",
            "headers": {**private, "Retry-After": {"schema": {"type": "integer", "minimum": 1}}},
        },
        503: {"description": "Playback runtime or upstream media is unavailable. Empty body.", "headers": private},
    }


@router.get(
    "/media/play/{artifact_id}",
    response_class=Response,
    operation_id="get_media_playback",
    responses=_playback_responses(head=False),
    openapi_extra={"parameters": _PLAYBACK_PARAMETERS},
)
@router.head(
    "/media/play/{artifact_id}",
    response_class=Response,
    operation_id="head_media_playback",
    responses=_playback_responses(head=True),
    openapi_extra={"parameters": _PLAYBACK_PARAMETERS},
)
async def play(request: Request, artifact_id: str):
    runtime = getattr(request.app.state, "media_workflows", None)
    if runtime is None or not runtime.ready:
        return Response(status_code=503, headers=_PRIVATE)
    grant = request.query_params.get("grant", "")
    token = request.query_params.get("token", "")
    if not grant or not token or len(token) > 256 or len(grant) > 256:
        return Response(status_code=403, headers=_PRIVATE)
    try:
        await validate_request(runtime, artifact_id, grant, token, request.query_params)
        playback = runtime.playback
        requested = request.headers.get("range")
        validate_range(requested)
        agent = request.headers.get("user-agent", "")
        lease = None
        if artifact_id.startswith("share_"):
            target, lease = await runtime.share_playback.resolve(artifact_id, grant, token, agent)
            mode = select_playback_mode(target, "auto", target.headers.get("User-Agent", target.headers.get("user-agent")) == agent)
        else:
            target, mode, lease = await playback.resolve_session(
                artifact_id,
                grant,
                token,
                agent,
                request.headers.get("X-Emby-User-Id") or request.query_params.get("user_id"),
                request.headers.get("X-Emby-Device-Id") or request.query_params.get("device_id"),
            )
        # A managed copy needs a renewable lease until the client finishes reading it.
        if mode == "redirect" and not lease:
            return RedirectResponse(await playback.http.validate_redirect(target.url), status_code=302, headers=_PRIVATE)
        async with AsyncExitStack() as stack:
            if lease:
                await stack.enter_async_context(runtime.playback_copies.stream_lease(lease))
            await stack.enter_async_context(playback.stream_slot())
            upstream = await stack.enter_async_context(playback.http.open(request.method, target, requested, request.headers))
            headers = {k: v for k, v in upstream.headers.items() if k.lower() in RESPONSE_HEADERS}
            headers.update(_PRIVATE)
            if request.method == "HEAD" or upstream.status_code == 304:
                response = Response(status_code=upstream.status_code, headers=headers)
                if "content-length" not in upstream.headers and "content-length" in response.headers:
                    del response.headers["content-length"]
                return response
            return _PlaybackResponse(playback.stream_body(upstream), status_code=upstream.status_code, headers=headers, resources=stack.pop_all())
    except MediaWorkflowError as exc:
        status = {"PLAYBACK_FORBIDDEN": 403, "PLAYBACK_RANGE_INVALID": 416, "PLAYBACK_LIMIT_REACHED": 429}.get(exc.code, 503)
        headers = {**_PRIVATE, "Retry-After": "1"} if status == 429 else _PRIVATE
        return Response(status_code=status, headers=headers)
