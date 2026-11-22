from __future__ import annotations

from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from admin import routes_crawler_api as crawler_api
from admin.routes_base import get_admin_user
from core.bootstrap import create_app


class StubUsecase:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.returns: dict[str, Any] = {}

    def _set(self, name: str, value: Any) -> None:
        self.returns[name] = value

    def _record(self, name: str, **kwargs: Any) -> Any:
        self.calls.append((name, kwargs))
        return self.returns.get(name, {"ok": True, "data": {}, "meta": {}, "error": None})

    async def items(self, **kwargs: Any) -> Any:
        return self._record("items", **kwargs)

    async def poster_sections(self) -> Any:
        return self._record("poster_sections")

    async def poster_raw_meta(self, *, item_ids: list[str]) -> Any:
        return self._record("poster_raw_meta", item_ids=item_ids)

    async def item_detail(self, *, item_id: int | str) -> Any:
        return self._record("item_detail", item_id=item_id)

    async def deliver_item(self, *, item_id: int | str, body: dict[str, Any]) -> Any:
        return self._record("deliver_item", item_id=item_id, body=body)

    async def list_plans(self) -> Any:
        return self._record("list_plans")

    async def list_runs(self, *, plan_id: str | None = None, limit: int = 50, offset: int = 0) -> Any:
        return self._record("list_runs", plan_id=plan_id, limit=limit, offset=offset)

    async def create_plan(self, body: dict[str, Any]) -> Any:
        return self._record("create_plan", body=body)

    async def update_plan(self, plan_id: str, patch: dict[str, Any]) -> Any:
        return self._record("update_plan", plan_id=plan_id, patch=patch)

    async def delete_plan(self, plan_id: str) -> Any:
        return self._record("delete_plan", plan_id=plan_id)

    async def run_plan_once(self, *, plan_id: str) -> Any:
        return self._record("run_plan_once", plan_id=plan_id)

    async def home_json(self, range: str = "all", source: str = "") -> Any:
        return self._record("home_json", range=range, source=source)

    async def task_dashboard(self, *, range: str = "day") -> Any:
        return self._record("task_dashboard", range=range)

    async def task_live(self) -> Any:
        return self._record("task_live")

    async def meta(self) -> Any:
        return self._record("meta")

    async def config_get(self) -> Any:
        return self._record("config_get")

    async def config_update(self, patch: dict[str, Any]) -> Any:
        return self._record("config_update", patch=patch)

    async def test_cd2(self, cfg: dict[str, Any] | None = None) -> Any:
        return self._record("test_cd2", cfg=cfg)


@pytest.fixture()
def stub_uc(monkeypatch: pytest.MonkeyPatch) -> StubUsecase:
    stub = StubUsecase()
    monkeypatch.setattr(crawler_api, "_uc", lambda _request: stub)
    return stub


@pytest.fixture()
def client(stub_uc: StubUsecase, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> TestClient:  # noqa: ARG001
    monkeypatch.setenv("CRAWLER_DB_PATH", str(tmp_path / "crawler.db"))
    monkeypatch.setenv("CRAWLER_OVERRIDES_FILE", str(tmp_path / "overrides.json"))
    monkeypatch.setenv("TG_BOT_DB_PATH", str(tmp_path / "tg_bot.db"))
    monkeypatch.setenv("TG_BOT_POLL_OFFSET_PATH", str(tmp_path / "tg_bot_offset.json"))
    monkeypatch.setenv("BLOB_STORE_DIR", str(tmp_path / "blob"))
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(tmp_path / "deadletter"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin.json"))

    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    with TestClient(app) as test_client:
        yield test_client
