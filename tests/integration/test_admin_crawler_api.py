"""NSFW BFF 集成测试（覆盖计划中的 N1-N5 五处事实纠错）。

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

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from admin import routes_crawler_api as crawler_api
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

    async def meta(self) -> Any:
        return self._record("meta")

    async def config_get(self) -> Any:
        return self._record("config_get")

    async def config_update(self, patch: dict[str, Any]) -> Any:
        return self._record("config_update", patch=patch)

    async def test_115(self, cookie: str) -> Any:
        return self._record("test_115", cookie=cookie)

    async def test_cd2(self, cfg: dict[str, Any] | None = None) -> Any:
        return self._record("test_cd2", cfg=cfg)


@pytest.fixture()
def stub_uc(monkeypatch: pytest.MonkeyPatch) -> StubUsecase:
    stub = StubUsecase()
    monkeypatch.setattr(crawler_api, "_uc", lambda _request: stub)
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

    resp = client.post("/admin/crawler/api/posters/deliver?id=123")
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


def test_deliver_respects_saved_default_cd2_target(
    client: TestClient,
    stub_uc: StubUsecase,
    tmp_path: Any,
) -> None:
    overrides_path = tmp_path / "overrides.json"
    overrides_path.write_text(
        json.dumps(
            {
                "deliver_115": {"enabled": True, "save_path": "/115-from-settings"},
                "deliver_cd2": {"enabled": True, "save_path": "/cd2-from-settings"},
                "deliver_defaults": {
                    "target": "cd2",
                    "default_save_path": "/cd2-from-settings",
                    "save_path_115": "/115-from-settings",
                    "save_path_cd2": "/cd2-from-settings",
                },
            }
        ),
        encoding="utf-8",
    )
    stub_uc._set("deliver_item", {"ok": True, "data": {"item_id": "124", "deliver_to": "cd2"}, "meta": {}, "error": None})

    resp = client.post("/admin/crawler/api/posters/deliver?id=124")
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["deliver_to"] == "cd2"

    name, kwargs = stub_uc.calls[-1]
    assert name == "deliver_item"
    assert kwargs["body"] == {"deliver_to": "cd2", "save_path": "/cd2-from-settings"}


def test_deliver_missing_save_path_returns_error_without_calling_usecase(client: TestClient, stub_uc: StubUsecase, monkeypatch: pytest.MonkeyPatch) -> None:
    """N2：所有默认路径都为空时，BFF 直接返 MISSING_SAVE_PATH，不调 deliver_item。"""

    monkeypatch.setattr(
        "crawler.config.load_crawler_config",
        lambda: _make_config(),
    )

    resp = client.post("/admin/crawler/api/posters/deliver?id=123")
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

    resp = client.post("/admin/crawler/api/tasks/toggle?id=t1&enabled=true")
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

    assert crawler_api._to_ms_ts("2026-05-01 18:38:17") == expected
    assert crawler_api._to_ms_ts(datetime(2026, 5, 1, 18, 38, 17)) == expected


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

    resp = client.get("/admin/crawler/api/posters")
    assert resp.status_code == 200, resp.text
    arr = _ok_data(resp.json())
    assert isinstance(arr, list) and arr
    poster = arr[0]
    assert set(poster.keys()) == _EXPECTED_POSTER_KEYS
    assert poster["status"] == "new"  # undelivered -> new
    assert poster["cover"] == "/admin/crawler/api/posters/100123/cover"
    assert poster["link"] == "https://example.com/t/100123"
    assert any(t in poster["tags"] for t in ("亚洲无码", "4K", "中字"))
    assert isinstance(poster["ts"], int) and poster["ts"] > 0


def test_poster_detail_normalizes_x1080x_legacy_title_link_and_desc(client: TestClient, stub_uc: StubUsecase) -> None:
    detail_url = "https://agaghhh.cc/forum.php?mod=viewthread&tid=1031190"
    archiver_url = "https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid=1031190"
    stub_uc._set(
        "item_detail",
        {
            "ok": True,
            "data": {
                "id": "1031190",
                "tid": "1031190",
                "title": "",
                "source": "x1080x",
                "section": "中文字幕",
                "detail_url": "",
                "status": "undelivered",
                "created_at": "2026-05-16 13:14:15",
                "preview_urls": ["https://img.example/1.jpg"],
                "delivery_tasks": [],
                "raw": json.dumps(
                    {
                        "summary": "这是第一段简介。",
                        "content": "这是第一段简介。\n第二段包含更多详情。",
                        "article_identity": {"canonical_detail_url": detail_url},
                        "raw": {
                            "fetch_url": archiver_url,
                            "archiver_url": archiver_url,
                            "fetch_meta": {"challenge_title_after": "SSIS-001 真正帖子标题"},
                        },
                    },
                    ensure_ascii=False,
                ),
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/posters/1031190")
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["title"] == "SSIS-001 真正帖子标题"
    assert data["link"] == detail_url
    assert data["desc"] == "这是第一段简介。"
    assert data["previewUrls"] == ["https://img.example/1.jpg"]


def test_list_posters_strips_discuz_archiver_suffix_and_forum_breadcrumb_desc(client: TestClient, stub_uc: StubUsecase) -> None:
    detail_url = "https://agaghhh.cc/forum.php?mod=viewthread&tid=1032299"
    stub_uc._set(
        "items",
        {
            "ok": True,
            "data": {
                "rows": [
                    {
                        "id": "1032299",
                        "tid": "1032299",
                        "title": "MIDA-619 [中文字幕](HD1080P) 示例标题 - BT综合区论坛 - Powered by Discuz! Archiver",
                        "source": "x1080x",
                        "section": "中文字幕",
                        "cover_url": "https://img.example/cover.jpg",
                        "detail_url": detail_url,
                        "status": "undelivered",
                        "created_at": "2026-05-16 12:34:56",
                        "raw": {
                            "summary": "论坛 ›",
                            "content": (
                                "论坛\n›\nBT综合区\n› MIDA-619 [中文字幕](HD1080P) 示例标题\n"
                                "发片员\nMIDA-619 [中文字幕](HD1080P) 示例标题\n"
                                "配信開始日：2026-04-30\n商品発売日：2026-05-04\n収録時間：150分"
                            ),
                        },
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/posters")
    assert resp.status_code == 200, resp.text
    poster = _ok_data(resp.json())[0]
    assert poster["title"] == "MIDA-619 [中文字幕](HD1080P) 示例标题"
    assert poster["desc"] == "配信開始日：2026-04-30"


def test_list_posters_backfills_t66y_desc_from_detail_when_list_row_has_no_raw(client: TestClient, stub_uc: StubUsecase) -> None:
    detail_url = "https://t66y.com/htm_data/2605/26/7261777.html"
    stub_uc._set(
        "items",
        {
            "ok": True,
            "data": {
                "rows": [
                    {
                        "id": "7261777",
                        "tid": "7261777",
                        "title": "[MP4/1.29G] [中文字幕] HMN-788 被住在垃圾屋裡的隱居不潔 香水純",
                        "source": "t66y",
                        "section": "高清中文字幕",
                        "cover_url": "https://qpic.ws/images/demo.jpg",
                        "detail_url": detail_url,
                        "status": "undelivered",
                        "created_at": "2026-05-17 00:00:00",
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set(
        "item_detail",
        {
            "ok": True,
            "data": {
                "id": "7261777",
                "tid": "7261777",
                "title": "[MP4/1.29G] [中文字幕] HMN-788 被住在垃圾屋裡的隱居不潔 香水純",
                "source": "t66y",
                "section": "高清中文字幕",
                "cover_url": "https://qpic.ws/images/demo.jpg",
                "detail_url": detail_url,
                "status": "undelivered",
                "created_at": "2026-05-17 00:00:00",
                "raw": json.dumps(
                    {
                        "summary": "【格式類型】：MP4",
                        "content": "【影片名稱】：HMN-788\n【格式類型】：MP4\n【影片大小】：1.29G",
                    },
                    ensure_ascii=False,
                ),
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/posters")
    assert resp.status_code == 200, resp.text
    poster = _ok_data(resp.json())[0]
    assert poster["desc"] == "【格式類型】：MP4"


def test_cover_endpoint_is_served_by_official_api(client: TestClient, stub_uc: StubUsecase, tmp_path: Any) -> None:
    cover = tmp_path / "cover.jpg"
    cover.write_bytes(b"fake-image")

    async def _cover(*, item_id: str) -> Any:
        assert item_id == "123"
        return cover

    stub_uc.cover = _cover  # type: ignore[attr-defined]

    resp = client.get("/admin/crawler/api/posters/123/cover")
    assert resp.status_code == 200
    assert resp.content == b"fake-image"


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

    resp = client.get("/admin/crawler/api/task-dash?range=day")
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert set(data.keys()) == {"buckets", "daily", "sections", "rhythm", "live_run", "kpi"}
    assert data["live_run"] is None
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
    resp = client.get("/admin/crawler/api/posters?source=sehuatang")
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

    resp = client.get("/admin/crawler/api/stats/section-stock?source=sht")
    assert resp.status_code == 200, resp.text
    arr = _ok_data(resp.json())
    assert arr == [{"name": "亚洲无码", "value": 42}]

    name, kwargs = stub_uc.calls[-1]
    assert name == "home_json"
    assert kwargs == {"range": "all", "source": "sehuatang"}


def test_tasks_upsert_create_preserves_sections_per_source_and_roundtrips_keywords(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "create_plan",
        {
            "ok": True,
            "data": {
                "plan": {
                    "id": "p1",
                    "name": "计划 A",
                    "enabled": True,
                    "sources": ["sehuatang", "t66y"],
                    "sections": {
                        "sehuatang": ["亚洲无码"],
                        "t66y": ["高清中文字幕"],
                    },
                    "keywords": ["中字", "无码"],
                    "cron_enabled": False,
                    "cron_expr": "",
                }
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set(
        "list_plans",
        {
            "ok": True,
            "data": {
                "plans": [
                    {
                        "id": "p1",
                        "name": "计划 A",
                        "enabled": True,
                        "sources": ["sehuatang", "t66y"],
                        "sections": {
                            "sehuatang": ["亚洲无码"],
                            "t66y": ["高清中文字幕"],
                        },
                        "keywords": ["中字", "无码"],
                        "cron_enabled": False,
                        "cron_expr": "",
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set("list_runs", {"ok": True, "data": {"runs": []}, "meta": {}, "error": None})

    resp = client.post(
        "/admin/crawler/api/tasks/upsert",
        json={
            "name": "计划 A",
            "sources": ["sehuatang", "t66y"],
            "sections_by_source": {
                "sehuatang": ["亚洲无码"],
                "t66y": ["高清中文字幕"],
            },
            "keywords": [" 中字 ", "", "无码", "中字"],
            "freq": "manual",
        },
    )
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())

    create_calls = [c for c in stub_uc.calls if c[0] == "create_plan"]
    assert create_calls, "create_plan was not called"
    _name, kwargs = create_calls[0]
    assert kwargs["body"]["sections"] == {
        "sehuatang": ["亚洲无码"],
        "t66y": ["高清中文字幕"],
    }
    assert kwargs["body"]["keywords"] == ["中字", "无码"]

    assert data["sections_by_source"] == {
        "sehuatang": ["亚洲无码"],
        "t66y": ["高清中文字幕"],
    }
    assert data["keywords"] == ["中字", "无码"]


def test_task_list_flattens_sections_from_all_sources(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "list_plans",
        {
            "ok": True,
            "data": {
                "plans": [
                    {
                        "id": "p-multi",
                        "name": "多源计划",
                        "enabled": True,
                        "sources": ["sehuatang", "t66y"],
                        "sections": {
                            "sehuatang": ["国产原创"],
                            "t66y": ["高清中文字幕"],
                        },
                        "keywords": ["字幕"],
                        "cron_enabled": False,
                        "cron_expr": "",
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set("list_runs", {"ok": True, "data": {"runs": []}, "meta": {}, "error": None})

    resp = client.get("/admin/crawler/api/tasks")
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data[0]["sections"] == ["国产原创", "高清中文字幕"]
    assert data[0]["sections_by_source"] == {
        "sehuatang": ["国产原创"],
        "t66y": ["高清中文字幕"],
    }
    assert data[0]["keywords"] == ["字幕"]


def test_tasks_upsert_update_passes_keywords_and_returns_keywords(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "update_plan",
        {
            "ok": True,
            "data": {
                "plan": {
                    "id": "p1",
                    "name": "计划 A",
                    "enabled": True,
                    "sources": ["sehuatang", "t66y"],
                    "sections": {
                        "sehuatang": ["亚洲无码"],
                        "t66y": ["高清中文字幕"],
                    },
                    "keywords": ["中字", "无码"],
                    "cron_enabled": False,
                    "cron_expr": "",
                }
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set(
        "list_plans",
        {
            "ok": True,
            "data": {
                "plans": [
                    {
                        "id": "p1",
                        "name": "计划 A",
                        "enabled": True,
                        "sources": ["sehuatang", "t66y"],
                        "sections": {
                            "sehuatang": ["亚洲无码"],
                            "t66y": ["高清中文字幕"],
                        },
                        "keywords": ["中字", "无码"],
                        "cron_enabled": False,
                        "cron_expr": "",
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set("list_runs", {"ok": True, "data": {"runs": []}, "meta": {}, "error": None})

    resp = client.post(
        "/admin/crawler/api/tasks/upsert",
        json={
            "id": "p1",
            "name": "计划 A",
            "sources": ["sehuatang", "t66y"],
            "sections_by_source": {
                "sehuatang": ["亚洲无码"],
                "t66y": ["高清中文字幕"],
            },
            "keywords": [" 中字 ", "", "无码", "中字"],
            "freq": "manual",
        },
    )
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())

    update_calls = [c for c in stub_uc.calls if c[0] == "update_plan"]
    assert update_calls, "update_plan was not called"
    _name, kwargs = update_calls[0]
    assert kwargs["plan_id"] == "p1"
    assert kwargs["patch"]["keywords"] == ["中字", "无码"]
    assert kwargs["patch"]["sections"] == {
        "sehuatang": ["亚洲无码"],
        "t66y": ["高清中文字幕"],
    }

    assert data["keywords"] == ["中字", "无码"]


def test_tasks_upsert_update_omitting_keywords_does_not_clear_existing_value(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "update_plan",
        {
            "ok": True,
            "data": {
                "plan": {
                    "id": "p1",
                    "name": "计划 B",
                    "enabled": True,
                    "sources": ["sehuatang"],
                    "sections": {"sehuatang": ["亚洲无码"]},
                    "keywords": ["保留原值"],
                    "cron_enabled": False,
                    "cron_expr": "",
                }
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set(
        "list_plans",
        {
            "ok": True,
            "data": {
                "plans": [
                    {
                        "id": "p1",
                        "name": "计划 B",
                        "enabled": True,
                        "sources": ["sehuatang"],
                        "sections": {"sehuatang": ["亚洲无码"]},
                        "keywords": ["保留原值"],
                        "cron_enabled": False,
                        "cron_expr": "",
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set("list_runs", {"ok": True, "data": {"runs": []}, "meta": {}, "error": None})

    resp = client.post(
        "/admin/crawler/api/tasks/upsert",
        json={
            "id": "p1",
            "name": "计划 B",
            "sources": ["sehuatang"],
            "sections_by_source": {"sehuatang": ["亚洲无码"]},
            "freq": "manual",
        },
    )
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())

    update_calls = [c for c in stub_uc.calls if c[0] == "update_plan"]
    assert update_calls, "update_plan was not called"
    _name, kwargs = update_calls[0]
    assert kwargs["plan_id"] == "p1"
    assert "keywords" not in kwargs["patch"]
    assert data["keywords"] == ["保留原值"]


def test_payload_to_plan_wrong_shape_keywords_normalizes_to_empty_list() -> None:
    payload = crawler_api._payload_to_plan(
        {
            "name": "计划 A",
            "sources": ["sehuatang"],
            "sections_by_source": {"sehuatang": ["亚洲无码"]},
            "keywords": {"bad": "shape"},
            "freq": "manual",
        }
    )

    assert payload["keywords"] == []


def test_payload_to_plan_wrong_shape_sources_normalizes_to_empty_list() -> None:
    payload = crawler_api._payload_to_plan(
        {
            "name": "计划 A",
            "sources": "sht",
            "sections": ["亚洲无码"],
            "freq": "manual",
        }
    )

    assert payload["sources"] == []
    assert payload["sections"] == {}


def test_payload_to_plan_update_omits_keywords_when_field_absent() -> None:
    payload = crawler_api._payload_to_plan(
        {
            "id": "p1",
            "name": "计划 B",
            "sources": ["sehuatang"],
            "sections_by_source": {"sehuatang": ["亚洲无码"]},
            "freq": "manual",
        },
        include_keywords=False,
    )

    assert "keywords" not in payload


def test_task_list_enabled_plan_without_runs_maps_to_ready_health(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "list_plans",
        {
            "ok": True,
            "data": {
                "plans": [
                    {
                        "id": "p-ready",
                        "name": "待运行计划",
                        "enabled": True,
                        "sources": ["sehuatang"],
                        "sections": {"sehuatang": ["亚洲无码"]},
                        "keywords": [],
                        "cron_enabled": False,
                        "cron_expr": "",
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set("list_runs", {"ok": True, "data": {"runs": []}, "meta": {}, "error": None})

    resp = client.get("/admin/crawler/api/tasks")
    assert resp.status_code == 200, resp.text
    task = _ok_data(resp.json())[0]
    assert task["runStatus"] == "never"
    assert task["healthStatus"] == "ready"
    assert task["lastOk"] is True
    assert task["lastCount"] == 0


def test_task_list_marks_running_run_as_running_not_failed(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "list_plans",
        {
            "ok": True,
            "data": {
                "plans": [
                    {
                        "id": "p-running",
                        "name": "x1080x 两页测试",
                        "enabled": True,
                        "sources": ["x1080x"],
                        "sections": {"x1080x": ["中文字幕"]},
                        "keywords": [],
                        "page_limit": 2,
                        "cron_enabled": False,
                        "cron_expr": "",
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set(
        "list_runs",
        {
            "ok": True,
            "data": {
                "runs": [
                    {
                        "id": "r-running",
                        "plan_id": "p-running",
                        "status": "running",
                        "started_at": "2026-05-06T14:58:29Z",
                        "summary": {"saved": 0, "jobs_total": 42, "jobs_pending": 40, "jobs_running": 1},
                    },
                    {
                        "id": "r-failed",
                        "plan_id": "p-running",
                        "status": "failed",
                        "started_at": "2026-05-06T13:58:29Z",
                        "summary": {"saved": 3},
                    },
                ]
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/tasks")
    assert resp.status_code == 200, resp.text
    task = _ok_data(resp.json())[0]
    assert task["runStatus"] == "running"
    assert task["healthStatus"] == "running"
    assert task["lastOk"] is False
    assert task["lastCount"] == 0
    assert task["page_limit"] == 2


def test_tasks_upsert_preserves_page_limit_from_payload(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "create_plan",
        {
            "ok": True,
            "data": {
                "plan": {
                    "id": "p-page-limit",
                    "name": "两页测试",
                    "enabled": True,
                    "sources": ["x1080x"],
                    "sections": {"x1080x": ["中文字幕"]},
                    "keywords": [],
                    "page_limit": 2,
                    "cron_enabled": False,
                    "cron_expr": "",
                }
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set(
        "list_plans",
        {
            "ok": True,
            "data": {
                "plans": [
                    {
                        "id": "p-page-limit",
                        "name": "两页测试",
                        "enabled": True,
                        "sources": ["x1080x"],
                        "sections": {"x1080x": ["中文字幕"]},
                        "keywords": [],
                        "page_limit": 2,
                        "cron_enabled": False,
                        "cron_expr": "",
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set("list_runs", {"ok": True, "data": {"runs": []}, "meta": {}, "error": None})

    resp = client.post(
        "/admin/crawler/api/tasks/upsert",
        json={
            "name": "两页测试",
            "sources": ["x1080x"],
            "sections_by_source": {"x1080x": ["中文字幕"]},
            "keywords": [],
            "page_limit": 2,
            "freq": "manual",
        },
    )

    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    calls = [call for call in stub_uc.calls if call[0] == "create_plan"]
    assert calls[0][1]["body"]["page_limit"] == 2
    assert data["page_limit"] == 2


def test_payload_to_plan_clamps_page_limit_by_source_metadata() -> None:
    assert (
        crawler_api._payload_to_plan(
            {
                "name": "计划 A",
                "sources": ["sehuatang"],
                "sections_by_source": {"sehuatang": ["亚洲无码"]},
                "page_limit": 999,
                "freq": "manual",
            }
        )["page_limit"]
        == 200
    )
    assert (
        crawler_api._payload_to_plan(
            {
                "name": "计划 B",
                "sources": ["t66y"],
                "sections_by_source": {"t66y": ["高清中文字幕"]},
                "page_limit": 99,
                "freq": "manual",
            }
        )["page_limit"]
        == 1
    )


def test_task_dashboard_exposes_live_run_summary_when_present(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "task_dashboard",
        {
            "ok": True,
            "data": {
                "buckets": 14,
                "daily": [{"sht": 0, "t66y": 0, "x1080x": 0} for _ in range(14)],
                "sections": [{"name": "亚洲无码", "value": 100}],
                "rhythm": [0] * 24,
                "live_run": {
                    "plan_id": "p1",
                    "plan_name": "计划 A",
                    "source": "sehuatang",
                    "section": "亚洲无码",
                    "runStatus": "running",
                    "healthStatus": "running",
                    "progress_text": "2 / 5",
                    "progress_pct": 40,
                },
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

    resp = client.get("/admin/crawler/api/task-dash?range=day")
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["live_run"] == {
        "plan_id": "p1",
        "plan_name": "计划 A",
        "source": "sehuatang",
        "section": "亚洲无码",
        "runStatus": "running",
        "healthStatus": "running",
        "progress_text": "2 / 5",
        "progress_pct": 40,
    }


def test_settings_config_roundtrip_and_helpers(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "config_get",
        {
            "ok": True,
            "data": {
                "deliver_115": {"enabled": True, "save_path": "/115"},
                "deliver_cd2": {"enabled": False, "url": "http://cd2.local", "save_path": "/cd2"},
                "deliver_defaults": {"target": "115", "default_save_path": "/115", "save_path_115": "/115", "save_path_cd2": "/cd2"},
                "deliver": {"notify_enabled": True},
                "browser": {"type": "firefox"},
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set(
        "config_update",
        {
            "ok": True,
            "data": {
                "deliver_115": {"enabled": True, "save_path": "/115-new"},
                "deliver_cd2": {"enabled": True, "url": "http://cd2-new.local", "save_path": "/cd2-new"},
                "deliver_defaults": {"target": "cd2", "default_save_path": "/cd2-new", "save_path_115": "/115-new", "save_path_cd2": "/cd2-new"},
                "deliver": {"notify_enabled": False},
                "browser": {"type": "chromium"},
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set("test_115", {"ok": True, "data": {"ok": True}, "meta": {}, "error": None})
    stub_uc._set("test_cd2", {"ok": True, "data": {"ok": True}, "meta": {}, "error": None})

    resp = client.get("/admin/crawler/api/settings")
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["defaults"]["target"] == "115"
    assert data["defaults"]["save_path"] == "/115"
    assert data["browser_type"] == "firefox"

    resp = client.post(
        "/admin/crawler/api/settings",
        json={
            "target": "cd2",
            "save_path": "/cd2-new",
            "save_path_115": "/115-new",
            "notify_enabled": False,
            "browser_type": "chromium",
        },
    )
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["defaults"]["target"] == "cd2"
    update_calls = [c for c in stub_uc.calls if c[0] == "config_update"]
    assert update_calls, "config_update was not called"
    _name, kwargs = update_calls[-1]
    assert kwargs["patch"]["deliver_defaults"]["target"] == "cd2"
    assert kwargs["patch"]["deliver_defaults"]["default_save_path"] == "/cd2-new"
    assert kwargs["patch"]["deliver_115"]["save_path"] == "/115-new"
    assert kwargs["patch"]["browser"]["type"] == "chromium"
    # cd2 投递配置（连接 + 保存路径）已迁移到统一配置中心（.env），不再经
    # /settings 写入 override JSON，避免两套来源打架、老弹窗改 cd2 静默失效。
    assert "deliver_cd2" not in kwargs["patch"]
    assert "save_path_cd2" not in kwargs["patch"]["deliver_defaults"]

    resp = client.post("/admin/crawler/api/settings/test-115", json={"cookie": "cookie-1"})
    assert resp.status_code == 200, resp.text
    _ok_data(resp.json())
    assert ("test_115", {"cookie": "cookie-1"}) in stub_uc.calls

    resp = client.post("/admin/crawler/api/settings/test-cd2", json={"base_url": "http://cd2-new.local"})
    assert resp.status_code == 200, resp.text
    _ok_data(resp.json())
    test_cd2_calls = [c for c in stub_uc.calls if c[0] == "test_cd2"]
    assert test_cd2_calls, "test_cd2 was not called"
    _name, kwargs = test_cd2_calls[-1]
    assert kwargs["cfg"]["base_url"] == "http://cd2-new.local"


def test_settings_update_parses_string_false_notify_enabled(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "config_update",
        {
            "ok": True,
            "data": {"deliver": {"notify_enabled": False}},
            "meta": {},
            "error": None,
        },
    )

    resp = client.post(
        "/admin/crawler/api/settings",
        json={"notify_enabled": "false"},
    )

    assert resp.status_code == 200, resp.text
    update_calls = [c for c in stub_uc.calls if c[0] == "config_update"]
    assert update_calls, "config_update was not called"
    _name, kwargs = update_calls[-1]
    assert kwargs["patch"]["deliver"]["notify_enabled"] is False
