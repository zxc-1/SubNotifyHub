from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router, stream_tasks
from services.netdisk_rapid.models import RapidTaskView


def _task(task_id: str, *, status: str) -> RapidTaskView:
    now = datetime.now(UTC)
    return RapidTaskView(
        task_id=task_id,
        batch_id=None,
        parent_task_id=None,
        source_type="openlist_path",
        provider="openlist",
        source_identity=f"source:{task_id}",
        source_path="/a.mkv",
        target_type="115_normal",
        target_cid="0",
        status=status,
        transfer_mode=None,
        material_mode=None,
        source_stage=None,
        progress_bytes=0,
        total_bytes=0,
        error_code=None,
        error_message=None,
        created_at=now,
        updated_at=now,
    )


class _StoreFailingFacade:
    """list_task_page 抛非领域异常（模拟 store OperationalError / database is locked）。"""

    async def list_task_page(self, *, limit: int, status: str | None):
        raise RuntimeError("database is locked")


class _FakeStreamRequest:
    def __init__(self, *, facade: object):
        self.app = FastAPI()
        self.app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
        self.app.state.netdisk_rapid = SimpleNamespace(facade=facade)

    async def is_disconnected(self) -> bool:
        return False


def _client(*, facade: object | None) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "admin"
    app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    if facade is not None:
        app.state.netdisk_rapid = SimpleNamespace(facade=facade)
    return TestClient(app, raise_server_exceptions=False)


def _read_first_event(resp) -> str:
    lines: list[str] = []
    for raw in resp.iter_lines():
        if raw == "":
            if lines:
                break
            continue
        lines.append(raw)
    return "\n".join(lines)


async def _read_first_stream_chunk(*, facade: object) -> str:
    response = await stream_tasks(_FakeStreamRequest(facade=facade))
    assert isinstance(response, StreamingResponse)

    iterator: AsyncIterator[Any] = response.body_iterator
    try:
        chunk = await anext(iterator)
    finally:
        close = getattr(iterator, "aclose", None)
        if close is not None:
            await close()

    if isinstance(chunk, bytes):
        return chunk.decode("utf-8")
    return str(chunk)


def test_stream_emits_error_event_when_runtime_unavailable() -> None:
    # 未设置 app.state.netdisk_rapid → facade 不可用
    with _client(facade=None) as client:
        with client.stream("GET", "/api/netdisk-rapid/tasks/stream") as resp:
            assert resp.status_code == 200
            assert "text/event-stream" in resp.headers.get("content-type", "")
            event = _read_first_event(resp)
    assert "event: error" in event


def test_stream_survives_non_domain_error_with_heartbeat() -> None:
    event = asyncio.run(_read_first_stream_chunk(facade=_StoreFailingFacade()))
    assert "event: heartbeat" in event
