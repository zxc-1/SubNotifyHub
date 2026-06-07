from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import mediahelp
from ports import app_context


class _LegacyWorker:
    def __init__(self) -> None:
        self.enqueued: list[Any] = []

    async def enqueue(self, content: Any) -> SimpleNamespace:
        self.enqueued.append(content)
        return SimpleNamespace(ok=True, status="queued")


def test_notify_mediahelp_falls_back_to_legacy_worker_when_app_context_not_ready(monkeypatch) -> None:
    app_context.set_ctx(None)
    monkeypatch.setattr(mediahelp, "verify_mediahelp_notify", lambda _request, _token: None)
    monkeypatch.setattr(mediahelp, "build_mediahelp_notification", lambda _payload: {"text": "ok"})

    app = FastAPI()
    app.include_router(mediahelp.router)
    worker = _LegacyWorker()
    app.state.notifier_worker = worker

    with TestClient(app) as client:
        response = client.post("/notify/mediahelp", json={"event": "example", "data": {}})

    assert response.status_code == 200
    assert response.json()["data"] == {"enqueued": True}
    assert worker.enqueued == [{"text": "ok"}]
