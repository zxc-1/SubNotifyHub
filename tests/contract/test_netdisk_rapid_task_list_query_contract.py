from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from services.netdisk_rapid.facade import NetdiskRapidFacade
from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TransferMode, TransferTaskRecord
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

_BASE = datetime(2026, 10, 1, tzinfo=UTC)


def _record(task_id: str, minute: int, status: TaskStatus) -> TransferTaskRecord:
    created = _BASE + timedelta(minutes=minute)
    return TransferTaskRecord(
        task_id=task_id,
        source_type="share_url",
        provider="115_share",
        source_identity=f"source:{task_id}",
        source_path="/a.mkv",
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.REJECT,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.NONE,
        status=status,
        created_at=created,
        updated_at=created,
    )


_SEED = (
    _record("task-1", 1, TaskStatus.SUCCESS),
    _record("task-2", 2, TaskStatus.FAILED),
    _record("task-3", 3, TaskStatus.CLEANED),
    _record("task-4", 4, TaskStatus.UPLOADING),
    _record("task-5", 5, TaskStatus.SUCCESS),
)


def _client(records: tuple[TransferTaskRecord, ...] = _SEED) -> TestClient:
    store = AsyncInMemoryNetdiskRapidStore()

    async def _seed() -> None:
        for record in records:
            await store.create_task(replace(record))

    asyncio.run(_seed())
    facade = NetdiskRapidFacade(NetdiskRapidTaskService(store=store), capability_gateway=None)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "admin"
    app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    app.state.netdisk_rapid = SimpleNamespace(facade=facade)
    return TestClient(app)


def _ids(body: dict) -> list[str]:
    return [item["task_id"] for item in body["data"]["items"]]


def test_list_tasks_default_order_stays_oldest_first() -> None:
    with _client() as client:
        body = client.get("/api/netdisk-rapid/tasks?limit=2").json()

    assert _ids(body) == ["task-1", "task-2"]
    assert body["data"]["next_cursor"] == "task-2"


def test_list_tasks_desc_returns_newest_first_and_cursor_continues() -> None:
    with _client() as client:
        first = client.get("/api/netdisk-rapid/tasks?limit=2&order=desc").json()
        second = client.get(f"/api/netdisk-rapid/tasks?limit=2&order=desc&cursor={first['data']['next_cursor']}").json()
        last = client.get(f"/api/netdisk-rapid/tasks?limit=2&order=desc&cursor={second['data']['next_cursor']}").json()

    assert _ids(first) == ["task-5", "task-4"]
    assert first["data"]["next_cursor"] == "task-4"
    assert _ids(second) == ["task-3", "task-2"]
    assert second["data"]["next_cursor"] == "task-2"
    assert _ids(last) == ["task-1"]
    assert last["data"]["next_cursor"] is None


def test_list_tasks_comma_separated_status_matches_any_value() -> None:
    with _client() as client:
        resp = client.get("/api/netdisk-rapid/tasks?status=success,cleaned&order=desc")

    assert resp.status_code == 200, resp.text
    assert _ids(resp.json()) == ["task-5", "task-3", "task-1"]


def test_list_tasks_status_counts_cover_all_tasks_regardless_of_filter_and_page() -> None:
    expected = {status.value: 0 for status in TaskStatus}
    expected.update({"success": 2, "failed": 1, "cleaned": 1, "uploading": 1})

    with _client() as client:
        unfiltered = client.get("/api/netdisk-rapid/tasks").json()["data"]
        filtered = client.get("/api/netdisk-rapid/tasks?status=failed&limit=1&cursor=task-1&order=desc").json()["data"]

    assert unfiltered["status_counts"] == expected
    assert filtered["status_counts"] == expected
    assert set(unfiltered) == {"items", "next_cursor", "status_counts"}
