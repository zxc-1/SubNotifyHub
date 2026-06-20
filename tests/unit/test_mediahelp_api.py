from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from api import mediahelp as mediahelp_api
from api.responses import ErrorCodes
from application.errors import TemporaryError
from ports.worker import EnqueueResult


@pytest.mark.asyncio
async def test_notify_mediahelp_falls_back_to_app_state_worker_when_get_ctx_raises_temporary_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import api.deps as api_deps

    enqueued: list[object] = []

    class _Worker:
        async def enqueue(self, content):  # type: ignore[no-untyped-def]
            enqueued.append(content)
            return EnqueueResult.ok_result()

    def _raise_temporary_error(_request):  # type: ignore[no-untyped-def]
        raise TemporaryError("ctx not ready", error_code=ErrorCodes.CONTEXT_NOT_READY, status_code=503)

    async def _json_body():
        return {"event": "mediahelp_test", "data": {"title": "Demo"}}

    request = SimpleNamespace(
        headers={},
        query_params={},
        client=SimpleNamespace(host="127.0.0.1"),
        url=SimpleNamespace(path="/notify/mediahelp"),
        app=SimpleNamespace(state=SimpleNamespace(notifier_worker=_Worker())),
        json=_json_body,
    )

    monkeypatch.setattr(mediahelp_api, "verify_mediahelp_notify", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(mediahelp_api, "build_mediahelp_notification", lambda _payload: SimpleNamespace(text="demo"))
    monkeypatch.setattr(api_deps, "get_ctx", _raise_temporary_error)

    response = await mediahelp_api.notify_mediahelp(request)

    assert response.status_code == 200
    assert len(enqueued) == 1
    body = json.loads(response.body.decode("utf-8"))
    assert body["success"] is True
    assert body["data"] == {"enqueued": True}
