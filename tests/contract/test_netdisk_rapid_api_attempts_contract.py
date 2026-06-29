from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    MaterialMode,
    SourceStage,
    TransferAttemptRecord,
    TransferMode,
)


class FakeFacade:
    def __init__(self) -> None:
        self.attempts: dict[str, tuple[TransferAttemptRecord, ...]] = {
            "task-1": (
                TransferAttemptRecord(
                    TransferMode.TARGET_HASH_RAPID,
                    error_code="TARGET_RAPID_MISS",
                    error_message="Bearer secret-token https://download.example/a",
                    material_mode=MaterialMode.STRICT_RAPID,
                    source_stage=SourceStage.OPENLIST,
                    reason="openlist.sha1",
                    phase="target_rapid_init",
                    run_no=1,
                ),
            )
        }

    async def list_attempts(self, task_id: str):
        if task_id not in self.attempts:
            raise NetdiskRapidError("TASK_NOT_FOUND", f"task not found: {task_id}")
        return self.attempts[task_id]


def _client(*, facade: FakeFacade) -> TestClient:
    app = FastAPI()
    app.include_router(router)

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    app.state.netdisk_rapid = SimpleNamespace(facade=facade)
    return TestClient(app)


def test_attempts_endpoint_returns_stable_phase_names() -> None:
    with _client(facade=FakeFacade()) as client:
        resp = client.get("/api/netdisk-rapid/tasks/task-1/attempts")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert isinstance(data["items"], list)
        assert data["items"][0]["phase"] == "target_rapid_init"
        assert data["items"][0]["transfer_mode"] == "target_hash_rapid"
        assert data["items"][0]["error_code"] == "TARGET_RAPID_MISS"
        assert data["items"][0]["run_no"] == 1


def test_attempts_endpoint_redacts_sensitive_text() -> None:
    with _client(facade=FakeFacade()) as client:
        resp = client.get("/api/netdisk-rapid/tasks/task-1/attempts")
        body = str(resp.json())
        assert "secret-token" not in body
        assert "https://download.example" not in body


def test_attempts_endpoint_returns_404_for_unknown_task() -> None:
    with _client(facade=FakeFacade()) as client:
        resp = client.get("/api/netdisk-rapid/tasks/missing/attempts")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "TASK_NOT_FOUND"
