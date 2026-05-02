"""NSFW v2 BFF 集成测试（覆盖计划中的 N1-N5 五处事实纠错）。

每个用例对应一条事实纠错：
- N1：UI POST 用 query 参数（不是 body）—— deliver / toggle 用例。
- N2：缺默认 save_path 时 BFF 主动返 MISSING_SAVE_PATH（不传给现有后端）。
- N3：task-dash 用 ``crawler.crawler_delivery_tasks`` 表 + ``status='success'``（间接覆盖：dashboard service 路径正确加载）。
- N4：``GET /posters`` 列表一次性返回 modal 所需全部字段（``id/tid/title/source/section/cover/status/ts/link/tags/desc``）。
- N5：来源映射在 BFF 端不做翻译（UI 提交 ``sehuatang``，BFF 直传给 ``_uc.items``）；``stats/section-stock`` 把 short key 翻译成后端 id。

注：项目有全局响应中间件（``core/middleware/response_envelope.py``），所有 ``/admin/*`` 响应会被
包成 ``{success, data, error, timestamp, trace_id}``。BFF 直接以 envelope 形状返回，中间件保留原值，
故测试断言读 ``body["success"]`` / ``body["data"]`` / ``body["error"]``。
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from admin import routes_crawler_v2_api as v2
from admin.routes_base import get_admin_user
from core.bootstrap import create_app


class StubUsecase:
    """记录被调用的方法名 + 参数；按测试预设返回值。"""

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


@pytest.fixture()
def stub_uc(monkeypatch: pytest.MonkeyPatch) -> StubUsecase:
    stub = StubUsecase()
    monkeypatch.setattr(v2, "_uc", lambda _request: stub)
    return stub


@pytest.fixture()
def client(stub_uc: StubUsecase, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> TestClient:  # noqa: ARG001
    # 把 startup 时初始化 SQLite 连接池要写的路径全部指到 tmp_path，避免 /data 只读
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
    with TestClient(app) as c:
        yield c


def _make_config(*, d115_path: str = "", cd2_path: str = "", d115_enabled: bool = False, cd2_enabled: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        deliver_115_enabled=d115_enabled,
        deliver_115_save_path=d115_path,
        deliver_cd2_enabled=cd2_enabled,
        deliver_cd2_save_path=cd2_path,
    )


def _ok_data(body: dict[str, Any]) -> Any:
    """从 envelope ``{success: True, data, error: None, ...}`` 拿 data。"""

    assert isinstance(body, dict), f"envelope must be dict, got {type(body).__name__}"
    assert body.get("success") is True, f"expected success=True, got {body!r}"
    return body.get("data")


def _err_obj(body: dict[str, Any]) -> dict[str, Any]:
    assert isinstance(body, dict)
    assert body.get("success") is False, f"expected success=False, got {body!r}"
    err = body.get("error") or {}
    assert isinstance(err, dict)
    return err


# ---------------------------------------------------------------------------
# N1 + N2：deliver 用 query 参数 + 缺 save_path 时主动返错
# ---------------------------------------------------------------------------


def test_deliver_uses_query_param_and_default_save_path(client: TestClient, stub_uc: StubUsecase, monkeypatch: pytest.MonkeyPatch) -> None:
    """N1：UI ``post('/posters/deliver', { id })`` 是 query；
    N2：BFF 注入默认 deliver_to/save_path 后再调 ``deliver_item``。
    """

    monkeypatch.setattr(
        "crawler.config.load_crawler_config",
        lambda: _make_config(d115_enabled=True, d115_path="/Movies/NSFW"),
    )
    stub_uc._set("deliver_item", {"ok": True, "data": {"item_id": "123", "deliver_to": "115"}, "meta": {}, "error": None})

    resp = client.post("/admin/crawler/v2/api/posters/deliver?id=123")
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["id"] == 123
    assert data["deliver_to"] == "115"

    # 必须用 query 参数 → BFF 把 id=123 映射到 item_id 整数
    assert stub_uc.calls
    name, kwargs = stub_uc.calls[-1]
    assert name == "deliver_item"
    assert kwargs["item_id"] == 123
    assert kwargs["body"] == {"deliver_to": "115", "save_path": "/Movies/NSFW"}


def test_deliver_missing_save_path_returns_error_without_calling_usecase(client: TestClient, stub_uc: StubUsecase, monkeypatch: pytest.MonkeyPatch) -> None:
    """N2：所有默认路径都为空时，BFF 直接返 MISSING_SAVE_PATH，不调 deliver_item。"""

    monkeypatch.setattr(
        "crawler.config.load_crawler_config",
        lambda: _make_config(),
    )

    resp = client.post("/admin/crawler/v2/api/posters/deliver?id=123")
    assert resp.status_code == 200, resp.text
    err = _err_obj(resp.json())
    assert err["code"] == "MISSING_SAVE_PATH"
    assert "保存路径" in err["message"]
    # 关键：deliver_item 不应被调用
    assert all(name != "deliver_item" for name, _ in stub_uc.calls)


# ---------------------------------------------------------------------------
# N1：toggle 用 query 参数
# ---------------------------------------------------------------------------


def test_toggle_uses_query_param(client: TestClient, stub_uc: StubUsecase) -> None:
    """``POST /tasks/toggle?id=t1&enabled=true`` 必须把 enabled=True 传给 update_plan."""

    stub_uc._set("update_plan", {"ok": True, "data": {"plan": {"id": "t1"}}, "meta": {}, "error": None})
    stub_uc._set(
        "list_plans",
        {
            "ok": True,
            "data": {
                "plans": [
                    {
                        "id": "t1",
                        "name": "x",
                        "enabled": True,
                        "sources": ["sehuatang"],
                        "sections": {"sehuatang": ["亚洲无码"]},
                        "cron_enabled": True,
                        "cron_expr": "0 3 * * *",
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set("list_runs", {"ok": True, "data": {"runs": []}, "meta": {}, "error": None})

    resp = client.post("/admin/crawler/v2/api/tasks/toggle?id=t1&enabled=true")
    assert resp.status_code == 200, resp.text
    _ok_data(resp.json())  # 仅断言 envelope 成功

    # 断言 update_plan 被传入正确的 patch
    update_calls = [c for c in stub_uc.calls if c[0] == "update_plan"]
    assert update_calls, "update_plan was not called"
    name, kwargs = update_calls[0]
    assert kwargs["plan_id"] == "t1"
    assert kwargs["patch"] == {"enabled": True}


# ---------------------------------------------------------------------------
# N4：列表一次性返完详情字段
# ---------------------------------------------------------------------------


_EXPECTED_POSTER_KEYS = {"id", "tid", "title", "source", "section", "cover", "status", "ts", "link", "tags", "desc"}


def test_to_ms_ts_treats_naive_db_time_as_utc() -> None:
    expected = int(datetime(2026, 5, 1, 18, 38, 17, tzinfo=timezone.utc).timestamp() * 1000)

    assert v2._to_ms_ts("2026-05-01 18:38:17") == expected
    assert v2._to_ms_ts(datetime(2026, 5, 1, 18, 38, 17)) == expected


def test_list_posters_field_set(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "items",
        {
            "ok": True,
            "data": {
                "rows": [
                    {
                        "id": "100123",
                        "tid": "100123",
                        "title": "[亚洲无码] 极品[4K]【中字】",
                        "source": "sehuatang",
                        "section": "亚洲无码",
                        "cover_url": "https://example.com/c.jpg",
                        "detail_url": "https://example.com/t/100123",
                        "status": "undelivered",
                        "created_at": "2024-08-01 12:34:56",
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/v2/api/posters")
    assert resp.status_code == 200, resp.text
    arr = _ok_data(resp.json())
    assert isinstance(arr, list) and arr
    poster = arr[0]
    assert set(poster.keys()) == _EXPECTED_POSTER_KEYS
    assert poster["status"] == "new"  # undelivered -> new
    assert poster["cover"] == "/admin/crawler/cover/100123"
    assert poster["link"] == "https://example.com/t/100123"
    assert any(t in poster["tags"] for t in ("亚洲无码", "4K", "中字"))
    assert isinstance(poster["ts"], int) and poster["ts"] > 0


# ---------------------------------------------------------------------------
# N3：task-dash 通过现有 task_dashboard usecase
# ---------------------------------------------------------------------------


def test_task_dashboard_returns_full_schema(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "task_dashboard",
        {
            "ok": True,
            "data": {
                "buckets": 14,
                "daily": [{"sht": 0, "t66y": 0, "x1080x": 0} for _ in range(14)],
                "sections": [{"name": "亚洲无码", "value": 100}],
                "rhythm": [0] * 24,
                "kpi": {
                    "crawl": {"value": 0, "trend": 0, "spark": [0] * 14},
                    "deliver": {"value": 0, "rate": 0, "spark": [0] * 14},
                    "fail": {"value": 0, "spark": [0] * 14},
                    "enabled": {"value": "1/1", "rate": 100},
                },
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/v2/api/task-dash?range=day")
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert set(data.keys()) == {"buckets", "daily", "sections", "rhythm", "kpi"}
    assert set(data["kpi"].keys()) == {"crawl", "deliver", "fail", "enabled"}

    # range 透传
    name, kwargs = stub_uc.calls[-1]
    assert name == "task_dashboard"
    assert kwargs == {"range": "day"}


# ---------------------------------------------------------------------------
# N5：UI 提交后端 id（sehuatang），BFF 不再翻译；short key 在 stats 端口翻译
# ---------------------------------------------------------------------------


def test_list_posters_passes_source_id_through(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set("items", {"ok": True, "data": {"rows": []}, "meta": {}, "error": None})
    resp = client.get("/admin/crawler/v2/api/posters?source=sehuatang")
    assert resp.status_code == 200, resp.text
    _ok_data(resp.json())
    name, kwargs = stub_uc.calls[-1]
    assert name == "items"
    assert kwargs["source"] == "sehuatang"


def test_section_stock_translates_short_key(client: TestClient, stub_uc: StubUsecase) -> None:
    """``GET /stats/section-stock?source=sht`` 内部翻译为 ``sehuatang`` 再传给 home_json。"""

    stub_uc._set(
        "home_json",
        {"ok": True, "data": {"sections": [{"name": "亚洲无码", "count": 42}]}, "meta": {}, "error": None},
    )

    resp = client.get("/admin/crawler/v2/api/stats/section-stock?source=sht")
    assert resp.status_code == 200, resp.text
    arr = _ok_data(resp.json())
    assert arr == [{"name": "亚洲无码", "value": 42}]

    name, kwargs = stub_uc.calls[-1]
    assert name == "home_json"
    assert kwargs == {"range": "all", "source": "sehuatang"}
