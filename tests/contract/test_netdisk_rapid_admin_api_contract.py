from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.routing import Match

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from services.admin_config.field_registry import FIELD_REGISTRY
from services.netdisk_rapid.models import RapidBatchView, RapidSubmitReceipt, RapidTaskView
from settings.all import Settings


class FakeFacade:
    def __init__(self) -> None:
        self.submitted = []
        self.tasks = [
            _task("task-1", status="success"),
            _task("task-2", status="failed"),
            _task("task-3", status="success"),
        ]
        self.batch = RapidBatchView(
            batch_id="batch-1",
            status="failed",
            expansion_status="completed",
            total_count=2,
            discovered_count=2,
            runnable_count=2,
            success_count=1,
            failed_count=1,
            skipped_count=0,
            running_count=0,
            cancelled_count=0,
            total_bytes=10,
            processed_bytes=10,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )

    async def submit_share(self, **kwargs):
        self.submitted.append(("share", kwargs))
        return RapidSubmitReceipt("task-new", "task", "pending", datetime.now(UTC))

    async def submit_openlist_path(self, **kwargs):
        self.submitted.append(("path", kwargs))
        return RapidSubmitReceipt("task-new", "task", "pending", datetime.now(UTC))

    async def submit_openlist_share(self, **kwargs):
        self.submitted.append(("share-openlist", kwargs))
        return RapidSubmitReceipt("task-new", "task", "pending", datetime.now(UTC))

    async def submit_openlist_directory(self, **kwargs):
        self.submitted.append(("directory", kwargs))
        return __import__("services.netdisk_rapid.models", fromlist=["RapidBatchSubmitReceipt"]).RapidBatchSubmitReceipt(
            "batch-new", "batch", "pending", "pending", None, 0, datetime.now(UTC)
        )

    async def get_task(self, task_id: str):
        return next(item for item in self.tasks if item.task_id == task_id)

    async def list_task_page(self, *, limit: int, cursor: str | None, status: str | None):
        rows = [item for item in self.tasks if status is None or item.status == status]
        if cursor:
            index = next(i for i, item in enumerate(rows) if item.task_id == cursor)
            rows = rows[index + 1 :]
        page = rows[:limit]
        next_cursor = page[-1].task_id if len(rows) > len(page) else None
        return tuple(page), next_cursor

    async def retry_task(self, task_id: str):
        return RapidSubmitReceipt(task_id, "task", "pending", datetime.now(UTC))

    async def cancel_task(self, task_id: str):
        return _task(task_id, status="cancelled")

    async def get_batch(self, batch_id: str):
        return self.batch

    async def retry_batch(self, batch_id: str):
        return self.batch

    async def cancel_batch(self, batch_id: str):
        return self.batch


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
        error_message="Bearer secret-token https://download.example/a" if status == "failed" else None,
        created_at=now,
        updated_at=now,
    )


def _client(*, enabled: bool | None = True, facade: FakeFacade | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(router)

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.state.settings = SimpleNamespace() if enabled is None else SimpleNamespace(NETDISK_RAPID_ENABLED=enabled)
    if facade is not None:
        app.state.netdisk_rapid = SimpleNamespace(facade=facade)
    return TestClient(app)


def _first_full_match_name(path: str, *, method: str = "GET") -> str | None:
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "root_path": "",
        "headers": [],
        "query_string": b"",
    }
    for route in router.routes:
        match, _child_scope = route.matches(scope)
        if match == Match.FULL:
            return str(route.name)
    return None


def test_cloud115_is_only_netdisk_rapid_settings_authority() -> None:
    assert not Path("settings/netdisk_rapid.py").exists()
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    for key in (
        "NETDISK_RAPID_ENABLED",
        "CLOUD115_OPEN_ACCESS_TOKEN",
        "CLOUD115_OPEN_REFRESH_TOKEN",
        "NETDISK_RAPID_BATCH_MAX_CONCURRENCY",
        "NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS",
        "NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS",
        "NETDISK_RAPID_CLEANUP_BATCH_SIZE",
    ):
        assert hasattr(settings, key)


def test_admin_registry_exposes_all_netdisk_rapid_fields_in_cloud115_group() -> None:
    fields = FIELD_REGISTRY["cloud115"]
    assert fields["open_access_token"].env_key == "CLOUD115_OPEN_ACCESS_TOKEN"
    assert fields["open_access_token"].sensitive is True
    assert fields["open_refresh_token"].env_key == "CLOUD115_OPEN_REFRESH_TOKEN"
    assert fields["open_refresh_token"].sensitive is True
    assert fields["rapid_openlist_token"].sensitive is True
    assert fields["rapid_enabled"].default is True
    assert fields["rapid_batch_max_concurrency"].env_key == "NETDISK_RAPID_BATCH_MAX_CONCURRENCY"
    assert fields["rapid_temp_resource_ttl_seconds"].env_key == "NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS"
    assert fields["rapid_cleanup_interval_seconds"].env_key == "NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS"
    assert fields["rapid_cleanup_batch_size"].env_key == "NETDISK_RAPID_CLEANUP_BATCH_SIZE"


def test_router_is_included_by_admin_routes_and_requires_auth() -> None:
    source = Path("admin/routes.py").read_text(encoding="utf-8")
    assert "routes_netdisk_rapid" in source
    route_source = Path("admin/routes_netdisk_rapid.py").read_text(encoding="utf-8")
    assert "dependencies=[Depends(get_admin_user)]" in route_source


def test_tasks_stream_static_route_precedes_dynamic_task_detail_route() -> None:
    assert _first_full_match_name("/api/netdisk-rapid/tasks/stream") == "stream_tasks"


def test_disabled_submit_returns_stable_error_but_history_query_works() -> None:
    with _client(enabled=False, facade=FakeFacade()) as client:
        resp = client.post("/api/netdisk-rapid/tasks", json={"source_type": "openlist_path", "path": "/a", "target_cid": "0", "target_type": "115_normal"})
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "NETDISK_RAPID_DISABLED"

        resp = client.get("/api/netdisk-rapid/tasks?limit=1")
        assert resp.status_code == 200
        assert resp.json()["data"]["items"][0]["task_id"] == "task-1"


def test_missing_enabled_setting_uses_default_enabled() -> None:
    with _client(enabled=None, facade=FakeFacade()) as client:
        resp = client.post("/api/netdisk-rapid/tasks", json={"source_type": "openlist_path", "path": "/a", "target_cid": "0", "target_type": "115_normal"})

        assert resp.status_code == 202
        assert resp.json()["data"]["task_id"] == "task-new"


def test_submit_and_paginated_list_contract_redacts_sensitive_text() -> None:
    facade = FakeFacade()
    with _client(enabled=True, facade=facade) as client:
        resp = client.post("/api/netdisk-rapid/tasks", json={"source_type": "openlist_path", "path": "/a", "target_cid": "0", "target_type": "115_normal"})
        assert resp.status_code == 202
        assert resp.json()["data"]["task_id"] == "task-new"

        page = client.get("/api/netdisk-rapid/tasks?limit=1&status=success").json()["data"]
        assert set(page) == {"items", "next_cursor"}
        assert page["items"][0]["task_id"] == "task-1"
        assert page["next_cursor"] == "task-1"

        failed_page = client.get("/api/netdisk-rapid/tasks?status=failed").json()["data"]
        body = str(failed_page)
        assert "secret-token" not in body
        assert "https://download.example" not in body


def test_batch_http_surface_is_aggregate_only() -> None:
    with _client(enabled=True, facade=FakeFacade()) as client:
        resp = client.get("/api/netdisk-rapid/batches/batch-1")
        assert resp.status_code == 200
        assert resp.json()["data"]["batch_id"] == "batch-1"
        assert client.get("/api/netdisk-rapid/batches/batch-1/tasks").status_code == 404


def test_tasks_stream_route_is_matched_before_dynamic_task_id() -> None:
    app = FastAPI()
    app.include_router(router)
    scope = {"type": "http", "method": "GET", "path": "/api/netdisk-rapid/tasks/stream", "root_path": "", "headers": []}

    for route in app.router.routes:
        match, _child_scope = route.matches(scope)
        if match is Match.FULL:
            assert getattr(route, "endpoint", None).__name__ == "stream_tasks"
            return

    raise AssertionError("GET /api/netdisk-rapid/tasks/stream was not registered")
