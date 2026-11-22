from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware
from starlette.routing import Match

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from services.admin_config.field_registry import FIELD_REGISTRY
from services.netdisk_rapid.credentials import RapidCredentialStore
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RapidBatchView, RapidSubmitReceipt, RapidTaskView, TaskStatus
from services.netdisk_rapid.provider_registry import SUPPORTED_SHARE_PROVIDERS, connection_provider_id
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
from settings.all import Settings


class FakeFacade:
    def __init__(self) -> None:
        self.submitted = []
        self.confirmed: list[str] = []
        self.confirm_error: NetdiskRapidError | None = None
        self.deleted: list[str] = []
        self.delete_error: NetdiskRapidError | None = None
        self.capability_refresh_values: list[bool] = []
        self.capability_error: NetdiskRapidError | None = None
        self.capabilities = {"mode": "native", "checked_at": datetime(2026, 7, 12, tzinfo=UTC), "providers": _sources()}
        self.capability_gateway = SimpleNamespace(get_capabilities=self.get_capabilities)
        self.enqueued: list[str] = []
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

    async def list_task_page(self, *, limit: int, cursor: str | None, status: str | tuple[str, ...] | None, order: str = "asc"):
        wanted = (status,) if isinstance(status, str) else status
        rows = [item for item in self.tasks if wanted is None or item.status in wanted]
        if order == "desc":
            rows.reverse()
        if cursor:
            index = next(i for i, item in enumerate(rows) if item.task_id == cursor)
            rows = rows[index + 1 :]
        page = rows[:limit]
        next_cursor = page[-1].task_id if len(rows) > len(page) else None
        return tuple(page), next_cursor

    async def count_tasks_by_status(self) -> dict[str, int]:
        counts = {status.value: 0 for status in TaskStatus}
        for item in self.tasks:
            counts[item.status] += 1
        return counts

    async def retry_task(self, task_id: str):
        return RapidSubmitReceipt(task_id, "task", "pending", datetime.now(UTC))

    async def confirm_task(self, task_id: str):
        self.confirmed.append(task_id)
        if self.confirm_error is not None:
            raise self.confirm_error
        self.enqueued.append(task_id)
        return RapidSubmitReceipt(task_id, "task", "pending", datetime.now(UTC))

    async def cancel_task(self, task_id: str):
        return _task(task_id, status="cancelled")

    async def delete_task(self, task_id: str):
        self.deleted.append(task_id)
        if self.delete_error is not None:
            raise self.delete_error
        return task_id

    async def get_batch(self, batch_id: str):
        return self.batch

    async def retry_batch(self, batch_id: str):
        return self.batch

    async def cancel_batch(self, batch_id: str):
        return self.batch

    async def get_capabilities(self, *, refresh: bool = False):
        self.capability_refresh_values.append(refresh)
        if self.capability_error is not None:
            raise self.capability_error
        return self.capabilities


def _sources(configured: set[str] | None = None) -> list[dict]:
    from services.netdisk_rapid.credentials import SOURCE_FIELDS

    configured = configured or set()
    return [
        {
            "provider": spec.name,
            "provider_id": connection_provider_id(spec.name),
            "label": spec.display_name,
            "configured": connection_provider_id(spec.name) in configured,
            "fields": list(SOURCE_FIELDS[connection_provider_id(spec.name)]),
        }
        for spec in SUPPORTED_SHARE_PROVIDERS
    ]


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
    assert fields["cookie"].env_key == "CLOUD115_COOKIE"
    assert fields["cookie"].sensitive is True
    assert "rapid_openlist_token" not in fields
    assert "rapid_openlist_base_url" not in fields
    assert fields["rapid_enabled"].default is True
    assert fields["rapid_batch_max_concurrency"].env_key == "NETDISK_RAPID_BATCH_MAX_CONCURRENCY"
    assert fields["rapid_temp_resource_ttl_seconds"].env_key == "NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS"
    assert fields["rapid_cleanup_interval_seconds"].env_key == "NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS"
    assert fields["rapid_cleanup_batch_size"].env_key == "NETDISK_RAPID_CLEANUP_BATCH_SIZE"
    # 本地缓存上限：保存后随 NETDISK_RAPID_ 前缀热重建运行时，不需要重启。
    assert fields["rapid_spool_max_bytes"].env_key == "NETDISK_RAPID_SPOOL_MAX_BYTES"
    assert fields["rapid_spool_max_bytes"].default == 100 * 1024**3
    assert fields["rapid_spool_max_bytes"].restart_required is False
    assert fields["rapid_spool_min_free_bytes"].env_key == "NETDISK_RAPID_SPOOL_MIN_FREE_BYTES"
    assert fields["rapid_spool_min_free_bytes"].default == 1024**3
    assert fields["rapid_spool_min_free_bytes"].restart_required is False


def test_router_is_included_by_admin_routes_and_requires_auth() -> None:
    source = Path("admin/routes.py").read_text(encoding="utf-8")
    assert "routes_netdisk_rapid" in source
    route_source = Path("admin/routes_netdisk_rapid.py").read_text(encoding="utf-8")
    assert "dependencies=[Depends(get_admin_user)]" in route_source


def test_tasks_stream_static_route_precedes_dynamic_task_detail_route() -> None:
    assert _first_full_match_name("/api/netdisk-rapid/tasks/stream") == "stream_tasks"


def test_capabilities_route_is_local_refreshable_and_write_only() -> None:
    facade = FakeFacade()
    facade.capabilities["providers"] = _sources({"quark"})
    with _client(enabled=True, facade=facade) as client:
        response = client.get("/api/netdisk-rapid/capabilities?refresh=true")
    assert response.status_code == 200
    body = response.json()
    data = body["data"]
    assert facade.capability_refresh_values == [True]
    assert data["mode"] == "native"
    assert data["providers"][0]["configured"] is True
    assert data["providers"][1]["configured"] is False
    assert [item["provider"] for item in data["providers"]] == [spec.name for spec in SUPPORTED_SHARE_PROVIDERS]
    assert [item["label"] for item in data["providers"]] == [spec.display_name for spec in SUPPORTED_SHARE_PROVIDERS]
    assert set(body) == {"success", "data", "error", "timestamp", "trace_id"}
    assert set(data) == {"mode", "checked_at", "providers"}
    assert all(set(item) == {"provider", "provider_id", "label", "configured", "fields"} for item in data["providers"])
    assert all(isinstance(item["fields"], list) for item in data["providers"])


def test_capabilities_lists_all_unconfigured_sources_without_remote_probe() -> None:
    facade = FakeFacade()
    with _client(enabled=True, facade=facade) as client:
        response = client.get("/api/netdisk-rapid/capabilities")
    assert response.status_code == 200
    assert response.json()["data"]["providers"] == _sources()
    assert facade.capability_refresh_values == [False]


def test_capabilities_probe_is_retired() -> None:
    facade = FakeFacade()
    with _client(enabled=True, facade=facade) as client:
        response = client.post("/api/netdisk-rapid/capabilities/probe", json={})
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "OPENLIST_RETIRED"
    assert facade.capability_refresh_values == []


def test_capabilities_reports_configuration_without_health_claim() -> None:
    facade = FakeFacade()
    facade.capabilities["providers"] = _sources({"quark"})
    with _client(enabled=True, facade=facade) as client:
        response = client.get("/api/netdisk-rapid/capabilities")
    row = response.json()["data"]["providers"][0]
    assert row["configured"] is True
    assert "status" not in row
    assert "message" not in row


def test_capabilities_route_preserves_gateway_error_code_and_redacts_details() -> None:
    facade = FakeFacade()
    facade.capability_error = NetdiskRapidError("CREDENTIAL_KEY_MISSING", "token=secret https://upstream.invalid")
    with _client(enabled=True, facade=facade) as client:
        response = client.get("/api/netdisk-rapid/capabilities")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "CREDENTIAL_KEY_MISSING"
    assert "secret" not in response.text
    assert "upstream.invalid" not in response.text


def test_capabilities_route_requires_admin_auth() -> None:
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-secret")
    app.include_router(router)
    app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    app.state.netdisk_rapid = SimpleNamespace(facade=FakeFacade())

    with TestClient(app) as client:
        response = client.get("/api/netdisk-rapid/capabilities")

    assert response.status_code in {401, 403}


def test_disabled_submit_returns_stable_error_but_history_query_works() -> None:
    with _client(enabled=False, facade=FakeFacade()) as client:
        resp = client.post(
            "/api/netdisk-rapid/tasks",
            json={"source_type": "share_url", "raw_url": "https://123pan.com/s/test", "target_cid": "0", "target_type": "115_normal"},
        )
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "NETDISK_RAPID_DISABLED"

        resp = client.get("/api/netdisk-rapid/tasks?limit=1")
        assert resp.status_code == 200
        assert resp.json()["data"]["items"][0]["task_id"] == "task-1"


def test_missing_enabled_setting_uses_default_enabled() -> None:
    with _client(enabled=None, facade=FakeFacade()) as client:
        resp = client.post(
            "/api/netdisk-rapid/tasks",
            json={"source_type": "share_url", "raw_url": "https://123pan.com/s/test", "target_cid": "0", "target_type": "115_normal"},
        )

        assert resp.status_code == 202
        assert resp.json()["data"]["task_id"] == "task-new"


def test_submit_and_paginated_list_contract_redacts_sensitive_text() -> None:
    facade = FakeFacade()
    with _client(enabled=True, facade=facade) as client:
        resp = client.post(
            "/api/netdisk-rapid/tasks",
            json={"source_type": "share_url", "raw_url": "https://123pan.com/s/test", "target_cid": "0", "target_type": "115_normal"},
        )
        assert resp.status_code == 202
        assert resp.json()["data"]["task_id"] == "task-new"

        page = client.get("/api/netdisk-rapid/tasks?limit=1&status=success").json()["data"]
        assert set(page) == {"items", "next_cursor", "status_counts"}
        assert page["items"][0]["task_id"] == "task-1"
        assert page["next_cursor"] == "task-1"
        assert page["status_counts"]["success"] == 2
        assert page["status_counts"]["failed"] == 1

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


def test_confirm_task_route_rejects_retired_history_without_enqueue() -> None:
    facade = FakeFacade()

    facade.confirm_error = NetdiskRapidError("OPENLIST_RETIRED", "legacy task cannot be replayed")
    with _client(enabled=True, facade=facade) as client:
        response = client.post("/api/netdisk-rapid/tasks/task-2/confirm")

    assert response.status_code == 410
    assert response.json()["error"]["code"] == "OPENLIST_RETIRED"
    assert facade.confirmed == ["task-2"]
    assert facade.enqueued == []


def test_confirm_task_route_preserves_domain_error() -> None:
    facade = FakeFacade()
    facade.confirm_error = NetdiskRapidError(
        "TASK_NOT_AWAITING_CONFIRMATION",
        "task is not awaiting confirmation: failed",
    )

    with _client(enabled=True, facade=facade) as client:
        response = client.post("/api/netdisk-rapid/tasks/task-2/confirm")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "TASK_NOT_AWAITING_CONFIRMATION"
    assert facade.confirmed == ["task-2"]


def test_disabled_confirm_returns_stable_error() -> None:
    facade = FakeFacade()

    with _client(enabled=False, facade=facade) as client:
        response = client.post("/api/netdisk-rapid/tasks/task-2/confirm")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "NETDISK_RAPID_DISABLED"
    assert facade.confirmed == []


def test_delete_task_route_skips_enabled_gate_when_facade_is_available() -> None:
    facade = FakeFacade()

    with _client(enabled=False, facade=facade) as client:
        response = client.delete("/api/netdisk-rapid/tasks/task-2")

    assert response.status_code == 200
    assert response.json()["data"] == {"task_id": "task-2", "deleted": True}
    assert facade.deleted == ["task-2"]


def test_delete_task_route_preserves_not_allowed_error() -> None:
    facade = FakeFacade()
    facade.delete_error = NetdiskRapidError(
        "TASK_DELETE_NOT_ALLOWED",
        "task status is not deletable: success",
    )

    with _client(enabled=True, facade=facade) as client:
        response = client.delete("/api/netdisk-rapid/tasks/task-1")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "TASK_DELETE_NOT_ALLOWED"
    assert facade.deleted == ["task-1"]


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


@pytest.mark.asyncio
async def test_source_credentials_http_is_write_only_and_preserves_unedited_fields() -> None:
    import httpx

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "admin"
    credentials = RapidCredentialStore(AsyncInMemoryNetdiskRapidStore())
    app.state.netdisk_rapid = SimpleNamespace(credentials=credentials)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
        first = await client.put("/api/netdisk-rapid/sources/quark", json={"values": {"cookie": "__puus=synthetic-secret", "temp_dir_id": "private-id"}})
        update = await client.put("/api/netdisk-rapid/sources/quark", json={"values": {"temp_dir_id": "updated-id"}})
        sources = await client.get("/api/netdisk-rapid/sources")
    assert first.status_code == update.status_code == sources.status_code == 200
    assert update.json()["data"] == {"provider_id": "quark", "configured": True, "revision": 2}
    assert set(first.json()["data"]) == {"provider_id", "configured", "revision"}
    assert "synthetic-secret" not in first.text + update.text + sources.text
    assert "private-id" not in first.text + update.text + sources.text
    assert "updated-id" not in update.text + sources.text
    source = next(row for row in sources.json()["data"]["items"] if row["provider_id"] == "quark")
    assert source["configured"] is True
    assert set(source) == {"provider", "provider_id", "label", "configured", "fields"}
    async with credentials.lease("quark") as material:
        assert material.values["cookie"] == "__puus=synthetic-secret"
        assert material.values["temp_dir_id"] == "updated-id"


@pytest.mark.parametrize(
    "method,path", [("GET", "/sources"), ("PUT", "/sources/quark"), ("POST", "/shares/list"), ("POST", "/shares/selection"), ("POST", "/capabilities/probe")]
)
def test_native_source_and_share_routes_require_admin_auth(method: str, path: str) -> None:
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-session")
    app.include_router(router)
    with TestClient(app) as client:
        response = client.request(method, "/api/netdisk-rapid" + path, json={"values": {"cookie": "synthetic-secret"}})
    assert response.status_code in {401, 403}
    assert "synthetic-secret" not in response.text
