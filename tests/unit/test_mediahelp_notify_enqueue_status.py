from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.requests import Request

from api import mediahelp as mediahelp_api
from api.responses import ErrorCodes
from application.errors import AppError
from notifier.mediahelp.models import MediaHelpNotifyPayload
from ports.worker import EnqueueResult, EnqueueStatus


class _Worker:
    def __init__(self, result: EnqueueResult) -> None:
        self.result = result

    async def enqueue(self, _content: object) -> EnqueueResult:
        return self.result


def _request_with_worker(worker: _Worker) -> Request:
    app = FastAPI()
    app.state.ctx = SimpleNamespace(notifier_worker=worker)
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/notify/mediahelp",
        "headers": [],
        "query_string": b"",
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
        "scheme": "http",
        "app": app,
    }
    return Request(scope)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enqueue_status", "expected_error_code"),
    [
        (EnqueueStatus.QUEUE_FULL, ErrorCodes.QUEUE_FULL),
        (EnqueueStatus.STOPPED, ErrorCodes.WORKER_NOT_STARTED),
    ],
)
async def test_notify_mediahelp_maps_enqueue_status_enum_to_precise_error_code(
    monkeypatch: pytest.MonkeyPatch,
    enqueue_status: EnqueueStatus,
    expected_error_code: str,
) -> None:
    monkeypatch.setattr(mediahelp_api, "get_remote_ip", lambda _request: "127.0.0.1")
    monkeypatch.setattr(mediahelp_api, "verify_mediahelp_notify", lambda _request, _token: None)
    monkeypatch.setattr(mediahelp_api, "build_mediahelp_notification", lambda _payload: object())

    request = _request_with_worker(
        _Worker(
            EnqueueResult.fail(
                status=enqueue_status,
                reason=enqueue_status.value,
            )
        )
    )

    with pytest.raises(AppError) as exc_info:
        await mediahelp_api.notify_mediahelp(
            request,
            MediaHelpNotifyPayload(event="media.updated", data={"title": "A"}),
        )

    assert exc_info.value.error_code == expected_error_code
    assert exc_info.value.status_code == 503


@pytest.mark.asyncio
async def test_notify_mediahelp_falls_back_to_legacy_app_state_worker_when_ctx_not_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import api.deps as api_deps
    from api.responses import ErrorCodes
    from application.errors import TemporaryError

    monkeypatch.setattr(mediahelp_api, "get_remote_ip", lambda _request: "127.0.0.1")
    monkeypatch.setattr(mediahelp_api, "verify_mediahelp_notify", lambda _request, _token: None)
    monkeypatch.setattr(mediahelp_api, "build_mediahelp_notification", lambda _payload: object())

    def _raise_context_not_ready(_request):
        raise TemporaryError("ctx missing", error_code=ErrorCodes.CONTEXT_NOT_READY, status_code=503)

    monkeypatch.setattr(api_deps, "get_ctx", _raise_context_not_ready)

    worker = _Worker(EnqueueResult.ok_result())
    app = FastAPI()
    app.state.notifier_worker = worker
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/notify/mediahelp",
        "headers": [],
        "query_string": b"",
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
        "scheme": "http",
        "app": app,
    }
    request = Request(scope)

    response = await mediahelp_api.notify_mediahelp(
        request,
        MediaHelpNotifyPayload(event="media.updated", data={"title": "A"}),
    )

    assert response.status_code == 200
