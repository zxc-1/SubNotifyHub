# -*- coding: utf-8 -*-
"""Batch 10 前置: dedup API 响应形状 baseline 契约测试。

目的:
- 把当前 dedup API 的成功/失败 envelope shape 与高频 endpoint 的 ``data``
  顶层键集合**显式锁死**, 作为 Batch 10 (M3 Pydantic ResponseModel) 的回归门禁。
- M3 的核心风险是 FastAPI ``response_model`` 默认 ``extra="ignore"``: schema
  漏字段会被 silently strip。本契约保证那种漏字段在切 schema 时**直接红测**,
  而不是依靠运行时偶发暴露。

覆盖策略:
- envelope: 每个 endpoint 都校验顶层 ``{"success", "data"|"error", "timestamp"}``
  存在且无多余键。
- per-endpoint ``data`` 顶层: 每个被 baseline 的 endpoint 显式声明
  ``EXPECTED_DATA_KEYS``, 通过 ``set==`` 校验一字不差。
- 选取的 endpoint 优先选**走空/不存在分支可少 stub** 的, 既覆盖代表性又
  控制 stub 维护成本。

不覆盖的范围:
- 嵌套 ``data`` 子对象 / list 元素结构 (例: groups[0] 的字段集合) 留给后续
  M3 落地阶段按 module 增量加; 当前 baseline 优先锁顶层。
- StreamingResponse / SSE 接口跳过 (M3 也会跳过)。
- 写操作 endpoint 优先走 dry-run 或失败路径以减少副作用。

重要发现 (Batch 10 前置阶段):
- 顶层 envelope 实际是 **5 键**: ``success`` / ``data`` / ``error`` /
  ``timestamp`` / ``trace_id``。不是 ``services/dedup/api/base.py`` 里
  ``_success_response`` / ``_error_response`` 返回的 3 键 — ``ResponseEnvelopeMiddleware``
  (``core/middleware/response_envelope.py``) 会在 ``/admin`` / ``/api`` 全谱
  路径上统一 normalize。成功响应被补为 ``error=None``, 错误响应被补为
  ``data=None``, 同时添加 ``trace_id`` (12 位 hex 或 ``X-Trace-Id`` 接入)。
- 这意味着 M3 实际接手的包装差异主要在**每个 endpoint 的 ``data``
  子结构**, envelope 本身的合同已由中间件理平。

Behavior contract: dedup API envelope keys and route response-model coverage stay explicit.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict

import pytest
from fastapi import Request as FastAPIRequest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import services.dedup as dedup_module
import services.dedup.api as dedup_api
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api._exceptions import DedupAPIRoute
from services.dedup.api.base import get_admin_user as get_dedup_admin_user

ROOT = Path(__file__).resolve().parents[2]

# ============================================================================
# Envelope contract — 所有 dedup API 共享
# ============================================================================

# ResponseEnvelopeMiddleware 后的 5 键统一合同 (success 与 error 都是这 5 键)
_ENVELOPE_KEYS = {"success", "data", "error", "timestamp", "trace_id"}
_ERROR_INNER_KEYS = {"code", "message"}
_NO_SCHEMA_ROUTES = {
    ("POST", "/api/dedup/clean/batch"),
    ("POST", "/api/dedup/select/preview"),
    ("GET", "/api/dedup/export/csv"),
    ("GET", "/api/dedup/poster"),
}
_SSE_ROUTE = ("GET", "/api/dedup/scan/{task_id}/sse")


def _assert_envelope_skeleton(payload: Dict[str, Any]) -> None:
    """5 键 envelope 骨架 (中间件保证的合同)。"""
    assert isinstance(payload, dict), f"payload must be dict, got {type(payload)}"
    assert set(payload.keys()) == _ENVELOPE_KEYS, f"envelope keys mismatch: got {set(payload.keys())}, expected {_ENVELOPE_KEYS}"
    assert isinstance(payload["timestamp"], str) and payload["timestamp"], "timestamp must be non-empty str"
    assert isinstance(payload["trace_id"], str) and payload["trace_id"], "trace_id must be non-empty str"


def _assert_success_envelope(payload: Dict[str, Any]) -> None:
    """成功 envelope: success=True, data 非空, error=None。"""
    _assert_envelope_skeleton(payload)
    assert payload["success"] is True, f"expected success=True, got {payload['success']!r}"
    assert payload["error"] is None, f"on success, error must be None; got {payload['error']!r}"
    assert isinstance(payload["data"], (dict, list)), f"data must be dict|list, got {type(payload['data'])}"


def _assert_error_envelope(payload: Dict[str, Any]) -> None:
    """错误 envelope: success=False, data=None, error={code, message}。"""
    _assert_envelope_skeleton(payload)
    assert payload["success"] is False, f"expected success=False, got {payload['success']!r}"
    assert payload["data"] is None, f"on error, data must be None; got {payload['data']!r}"
    err = payload["error"]
    assert isinstance(err, dict) and set(err.keys()) == _ERROR_INNER_KEYS, (
        f"error.keys mismatch: got {set(err.keys()) if isinstance(err, dict) else err}, expected {_ERROR_INNER_KEYS}"
    )
    assert isinstance(err["code"], str) and err["code"], "error.code must be non-empty str"
    assert isinstance(err["message"], str) and err["message"], "error.message must be non-empty str"


def _assert_data_keys(payload: Dict[str, Any], expected: set[str]) -> None:
    """``data`` 顶层键集合必须**完全相等** (一字不差)。"""
    actual = set(payload["data"].keys())
    missing = expected - actual
    extra = actual - expected
    assert not missing and not extra, f"data keys mismatch: missing={missing or 'none'}, extra={extra or 'none'}, expected={expected}, got={actual}"


def _dedup_api_routes() -> list[APIRoute]:
    return [route for route in dedup_api.router.routes if isinstance(route, APIRoute)]


def _single_method(route: APIRoute) -> str:
    methods = set(route.methods or set())
    assert len(methods) == 1, f"dedup route must expose one method: {route.path} {methods}"
    return next(iter(methods))


def _route_key(route: APIRoute) -> tuple[str, str]:
    return (_single_method(route), route.path)


def _count_explicit_response_model_decorators() -> int:
    total = 0
    for path in (ROOT / "services" / "dedup" / "api").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and isinstance(decorator.func.value, ast.Name)
                    and decorator.func.value.id == "router"
                    and any(keyword.arg == "response_model" for keyword in decorator.keywords)
                ):
                    total += 1
    return total


# ============================================================================
# 测试 client + 工厂注入工具
# ============================================================================


def _make_client() -> TestClient:
    """与 ``test_dedup_clean_api.py`` 相同的 client fixture: 真 ``create_app`` +
    覆盖 admin 鉴权依赖。"""
    app = create_app()

    def _admin_user(_request: FastAPIRequest) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


def test_dedup_route_inventory_and_response_model_contract() -> None:
    """锁住当前 route/schema 统计口径, 避免新增路由绕过兜底或 schema 守门。"""
    routes = _dedup_api_routes()
    route_keys = {_route_key(route) for route in routes}

    assert len(routes) == 65
    assert sum(isinstance(route, DedupAPIRoute) for route in routes) == 65
    assert _count_explicit_response_model_decorators() == 61

    assert _SSE_ROUTE in route_keys
    assert _NO_SCHEMA_ROUTES <= route_keys

    no_schema_routes = {_route_key(route) for route in routes if route.response_model is None}
    assert no_schema_routes == _NO_SCHEMA_ROUTES
    assert sum(route.response_model is not None for route in routes) == 61

    sse_route = next(route for route in routes if _route_key(route) == _SSE_ROUTE)
    assert sse_route.response_model is Any


# ============================================================================
# 1. /scan/active — 无活跃任务 (走 has_active=False 分支, 零 stub)
# ============================================================================


def test_scan_active_no_task_envelope_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    """无活跃任务时, ``/scan/active`` 返回 ``{has_active: False}`` 单键。"""

    class _TaskStore:
        async def get_latest_active_task(self) -> Any:  # noqa: D401
            return None

    monkeypatch.setattr(
        "services.dedup.stores.task_store.get_task_store",
        lambda *args, **kwargs: _TaskStore(),
    )

    with _make_client() as client:
        response = client.get("/admin/api/dedup/scan/active")
    assert response.status_code == 200
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(payload, {"has_active"})
    assert payload["data"]["has_active"] is False


# ============================================================================
# 2. /scan/{task_id} — 不存在任务 (走 404 错误 envelope)
# ============================================================================


def test_scan_status_not_found_error_envelope_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    """``/scan/{task_id}`` 任务不存在时, 返回标准 error envelope 与
    ``dedup.scan.task_not_found`` 错误码。"""

    class _Scanner:
        async def get_task_status(self, task_id: str) -> Any:  # noqa: D401, ARG002
            return None

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/scan/nonexistent-task-id")
    assert response.status_code == 404
    payload = response.json()
    _assert_error_envelope(payload)
    assert payload["error"]["code"] == "dedup.scan.task_not_found"


# ============================================================================
# 3. /schedule/config — 直接读 ConfigStore 持久化的 ScheduleConfig
# ============================================================================


def test_schedule_config_envelope_baseline() -> None:
    """``/schedule/config`` 返回 5 个固定 UI 字段, 不允许多/少。"""
    with _make_client() as client:
        response = client.get("/admin/api/dedup/schedule/config")
    assert response.status_code == 200
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(
        payload,
        {"enabled", "scan_cron", "clean_enabled", "clean_cron", "use_incremental"},
    )


# ============================================================================
# 4. /schedule/status — 6 个固定 UI 字段
# ============================================================================


def test_schedule_status_envelope_baseline() -> None:
    """``/schedule/status`` 返回 6 个固定 UI 字段。"""
    with _make_client() as client:
        response = client.get("/admin/api/dedup/schedule/status")
    assert response.status_code == 200
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(
        payload,
        {
            "running",
            "last_scan_time",
            "last_clean_time",
            "next_scan_time",
            "next_clean_time",
            "current_task_id",
        },
    )


# ============================================================================
# 5. /monitor/config — 3 个固定字段 (enabled / strategy / score_threshold)
# ============================================================================


def test_monitor_config_envelope_baseline() -> None:
    """``/monitor/config`` 返回 IngestMonitor 三件套字段。"""
    with _make_client() as client:
        response = client.get("/admin/api/dedup/monitor/config")
    assert response.status_code == 200
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(payload, {"enabled", "strategy", "score_threshold"})


# ============================================================================
# 6. /monitor/logs — 空日志 (走 IngestMonitor 单例的内存默认状态)
# ============================================================================


def test_monitor_logs_empty_envelope_baseline() -> None:
    """``/monitor/logs`` 空列表时返回 ``{logs: [], total_count: 0}``。"""
    with _make_client() as client:
        response = client.get("/admin/api/dedup/monitor/logs?limit=10")
    assert response.status_code == 200
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(payload, {"logs", "total_count"})
    assert isinstance(payload["data"]["logs"], list)
    assert isinstance(payload["data"]["total_count"], int)


def test_monitor_logs_include_log_id_for_actionable_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    """时间轴行内操作依赖 ``log_id``; 列表响应必须直接携带该字段。"""
    from services.dedup.models import MonitorLog

    class _Monitor:
        async def get_logs(self, limit: int = 50, *, fail_fast: bool = False):  # noqa: ARG002
            return [
                MonitorLog(
                    log_id="log-actionable-1",
                    timestamp="2026-05-05T00:00:00+00:00",
                    file_path="/media/new.mkv",
                    file_name="new.mkv",
                    media_id="tmdb:1",
                    duplicate_of="/media/old.mkv",
                    new_score=80,
                    existing_score=70,
                    action_taken="pending",
                    result="pending",
                )
            ]

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: _Monitor())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/monitor/logs?limit=10")

    assert response.status_code == 200, response.text
    payload = response.json()
    _assert_success_envelope(payload)
    log = payload["data"]["logs"][0]
    assert log["log_id"] == "log-actionable-1"
    assert set(log) == {
        "log_id",
        "timestamp",
        "file_path",
        "file_name",
        "media_id",
        "duplicate_of",
        "new_score",
        "existing_score",
        "action_taken",
        "result",
    }


# ============================================================================
# 7. /groups — 走 groups=None 分支 (零 stub: scanner 返回 None 就走空响应)
# ============================================================================


def test_groups_no_result_envelope_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    """``/groups`` 无扫描结果时, 返回固定 8 个字段, ``filters`` 子对象固定 3 键。

    Batch 10 Phase D 修了 handler 一致性: 无结果分支也带 ``sort_by`` /
    ``sort_order`` (跟有结果分支对齐), 这样 schema 化才能干净覆盖两个分支。
    """

    class _Scanner:
        async def get_duplicate_groups(self, task_id: Any = None) -> Any:  # noqa: ARG002
            return None

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/groups?task_id=missing")
    assert response.status_code == 200
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(
        payload,
        {"groups", "total_count", "page", "page_size", "total_pages", "sort_by", "sort_order", "filters"},
    )
    # filters 子对象顶层键也是契约一部分
    assert set(payload["data"]["filters"].keys()) == {"media_type", "match_type", "path_filter"}


# ============================================================================
# 8. /pending — 空队列 (PendingQueue 默认状态)
# ============================================================================


def test_pending_queue_empty_envelope_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    """``/pending`` 空队列时返回固定 5 个分页字段。"""

    class _Queue:
        async def list_pending(self, page: int, page_size: int, status: Any = None) -> Any:  # noqa: ARG002
            return [], 0

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: _Queue())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/pending?page=1&page_size=20")
    assert response.status_code == 200
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(
        payload,
        {"items", "total_count", "page", "page_size", "total_pages"},
    )


def test_pending_single_actions_accept_empty_body_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """UI 单条确认/拒绝可以不传显式选项; API 必须使用默认值而不是空体 500。"""

    calls: list[tuple[str, str, Any]] = []

    class _Queue:
        async def approve(self, item_id: str, action: str) -> Any:
            calls.append(("approve", item_id, action))
            return SimpleNamespace(
                item_id=item_id,
                status="resolved",
                resolved_action=action,
                resolved_at="2026-05-05T00:00:00+00:00",
            )

        async def reject(self, item_id: str, add_to_whitelist: bool) -> Any:
            calls.append(("reject", item_id, add_to_whitelist))
            return SimpleNamespace(
                item_id=item_id,
                status="rejected",
                resolved_action="reject",
                resolved_at="2026-05-05T00:00:00+00:00",
            )

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: _Queue())

    with _make_client() as client:
        approve = client.post("/admin/api/dedup/pending/item-1/approve")
        reject = client.post("/admin/api/dedup/pending/item-2/reject")

    assert approve.status_code == 200, approve.text
    assert reject.status_code == 200, reject.text
    assert calls == [("approve", "item-1", "keep_new"), ("reject", "item-2", False)]
    assert approve.json()["data"]["resolved_action"] == "keep_new"
    assert reject.json()["data"]["resolved_action"] == "reject"


def test_pending_batch_routes_are_not_shadowed_by_item_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    """``/pending/batch/*`` 必须命中批量 handler, 不能被 ``/{item_id}`` 动态路由抢走。"""

    calls: list[tuple[str, list[str], Any]] = []

    class _Queue:
        async def batch_approve(self, item_ids: list[str], action: str) -> dict[str, Any]:
            calls.append(("batch_approve", item_ids, action))
            return {"total": len(item_ids), "success_count": len(item_ids), "failed_count": 0, "failed_ids": []}

        async def batch_reject(self, item_ids: list[str], add_to_whitelist: bool) -> dict[str, Any]:
            calls.append(("batch_reject", item_ids, add_to_whitelist))
            return {"total": len(item_ids), "success_count": len(item_ids), "failed_count": 0, "failed_ids": []}

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: _Queue())

    with _make_client() as client:
        approve = client.post("/admin/api/dedup/pending/batch/approve", json={"item_ids": ["a", "b"]})
        reject = client.post("/admin/api/dedup/pending/batch/reject", json={"item_ids": ["c"]})

    assert approve.status_code == 200, approve.text
    assert reject.status_code == 200, reject.text
    assert calls == [("batch_approve", ["a", "b"], "keep_new"), ("batch_reject", ["c"], False)]
    assert approve.json()["data"]["total"] == 2
    assert reject.json()["data"]["total"] == 1


# ============================================================================
# 9. /templates — 模板列表 (内置模板, 不需 stub)
# ============================================================================


def test_templates_list_envelope_baseline() -> None:
    """``/templates`` 返回 ``{templates, active_template, total_count}`` 三键。"""
    with _make_client() as client:
        response = client.get("/admin/api/dedup/templates")
    assert response.status_code == 200
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(payload, {"templates", "active_template", "total_count"})


# ============================================================================
# 10. /templates/{name} — 不存在模板 (走 404 错误 envelope)
# ============================================================================


def test_template_not_found_error_envelope_baseline() -> None:
    """``/templates/{name}`` 不存在时返回 ``dedup.templates.not_found`` 错误。"""
    with _make_client() as client:
        response = client.get("/admin/api/dedup/templates/__definitely_not_real__")
    assert response.status_code == 404
    payload = response.json()
    _assert_error_envelope(payload)
    assert payload["error"]["code"] == "dedup.templates.not_found"


# ============================================================================
# 11. /monitor/logs/pending — 空队列 (Finding 1 补丁后纳入 baseline)
# ============================================================================


def test_monitor_logs_pending_empty_envelope_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    """``/monitor/logs/pending`` 空列表时返回 ``{items: [], total_count: 0}``。"""

    class _Monitor:
        async def get_pending_logs(self, limit: int, *, fail_fast: bool = False):  # noqa: ARG002
            return []

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: _Monitor())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/monitor/logs/pending?limit=10")
    assert response.status_code == 200
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(payload, {"items", "total_count"})
    assert payload["data"]["items"] == []
    assert payload["data"]["total_count"] == 0


# ============================================================================
# 12. /monitor/logs/{id} — 不存在 log (走 404 错误 envelope)
# ============================================================================


def test_monitor_log_detail_not_found_error_envelope_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    """``/monitor/logs/{log_id}`` 不存在时返回 ``dedup.monitor.log_not_found`` 错误。"""

    class _Monitor:
        async def get_log_by_id(self, log_id: str, *, fail_fast: bool = False):  # noqa: ARG002
            return None

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: _Monitor())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/monitor/logs/does-not-exist")
    assert response.status_code == 404
    payload = response.json()
    _assert_error_envelope(payload)
    assert payload["error"]["code"] == "dedup.monitor.log_not_found"


# ============================================================================
# 13. /monitor/logs/{id}/merge — 成功路径 6 键 (含 affected_files)
# ============================================================================


def test_monitor_log_merge_success_envelope_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    """``POST /monitor/logs/{log_id}/merge`` 成功返回 6 键 ``data``。"""
    from services.dedup.services.ingest_monitor import LogActionResult

    class _Monitor:
        async def merge_versions(self, log_id: str):
            return LogActionResult(
                success=True,
                log_id=log_id,
                action="merge",
                message="ok",
                old_status="pending",
                new_status="merged",
                affected_files=["/srv/a", "/srv/b"],
            )

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: _Monitor())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/monitor/logs/log-1/merge")
    assert response.status_code == 200, response.text
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(
        payload,
        {"log_id", "action", "message", "old_status", "new_status", "affected_files"},
    )


# ============================================================================
# 14. /monitor/logs/{id}/keep_new — 成功路径 6 键 (Finding 1 / B2 7-of-7 收尾)
# ============================================================================


def test_monitor_log_keep_new_success_envelope_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    """``POST /monitor/logs/{log_id}/keep_new`` 成功返回 6 键 ``data``。"""
    from services.dedup.services.ingest_monitor import LogActionResult

    class _Monitor:
        async def keep_new(self, log_id: str):
            return LogActionResult(
                success=True,
                log_id=log_id,
                action="keep_new",
                message="ok",
                old_status="pending",
                new_status="kept_new",
                affected_files=["/srv/new"],
            )

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: _Monitor())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/monitor/logs/log-1/keep_new")
    assert response.status_code == 200, response.text
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(
        payload,
        {"log_id", "action", "message", "old_status", "new_status", "affected_files"},
    )
    assert payload["data"]["action"] == "keep_new"
    assert payload["data"]["affected_files"] == ["/srv/new"]


# ============================================================================
# 15. /monitor/logs/{id}/keep_old — 成功路径 6 键
# ============================================================================


def test_monitor_log_keep_old_success_envelope_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    """``POST /monitor/logs/{log_id}/keep_old`` 成功返回 6 键 ``data``。"""
    from services.dedup.services.ingest_monitor import LogActionResult

    class _Monitor:
        async def keep_old(self, log_id: str):
            return LogActionResult(
                success=True,
                log_id=log_id,
                action="keep_old",
                message="ok",
                old_status="pending",
                new_status="kept_old",
                affected_files=["/srv/old"],
            )

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: _Monitor())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/monitor/logs/log-1/keep_old")
    assert response.status_code == 200, response.text
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(
        payload,
        {"log_id", "action", "message", "old_status", "new_status", "affected_files"},
    )
    assert payload["data"]["action"] == "keep_old"
    assert payload["data"]["affected_files"] == ["/srv/old"]


# ============================================================================
# 16. /monitor/logs/{id}/ignore — 成功路径; handler 显式返 5 键 (无 affected_files),
#     Pydantic response_model 用 Optional 默认 None 兜底, 序列化后输出 6 键
#     (affected_files=None) — 这条 baseline 同时锁住 "handler 5 键 + Optional 兜底
#     行为" 与 "extra=forbid 不会拒掉 missing optional"。
# ============================================================================


def test_monitor_log_ignore_success_envelope_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    """``POST /monitor/logs/{log_id}/ignore`` 成功路径 contract baseline。"""
    from services.dedup.services.ingest_monitor import LogActionResult

    class _Monitor:
        async def ignore_log(self, log_id: str):
            return LogActionResult(
                success=True,
                log_id=log_id,
                action="ignore",
                message="ok",
                old_status="pending",
                new_status="ignored",
                affected_files=[],
            )

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: _Monitor())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/monitor/logs/log-1/ignore")
    assert response.status_code == 200, response.text
    payload = response.json()
    _assert_success_envelope(payload)
    # ignore handler 不返 affected_files; schema Optional 默认 None;
    # 期望 5 个必有键 ⊆ data, 且 data 总键数 ≤ 6 (extra=forbid 守门).
    required = {"log_id", "action", "message", "old_status", "new_status"}
    actual = set(payload["data"].keys())
    assert required <= actual, f"required keys missing: {required - actual}"
    assert actual <= required | {"affected_files"}, f"unexpected extra keys: {actual - required - {'affected_files'}}"
    assert payload["data"]["action"] == "ignore"


# ============================================================================
# 17. /monitor/logs/batch — 批量处理空 results
# ============================================================================


def test_monitor_logs_batch_empty_envelope_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    """``POST /monitor/logs/batch`` 返回 ``{success_count, failed_count, results}`` 三键。"""
    from services.dedup.services.ingest_monitor import BatchLogActionResult

    class _Monitor:
        async def batch_process_logs(self, log_ids, action):  # noqa: ARG002
            return BatchLogActionResult(success_count=0, failed_count=0, results=[])

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: _Monitor())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/monitor/logs/batch",
            json={"log_ids": ["log-x"], "action": "ignore"},
        )
    assert response.status_code == 200, response.text
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(payload, {"success_count", "failed_count", "results"})
    assert payload["data"]["results"] == []


# ============================================================================
# 18. GET /export — 空扫描结果时 data 顶层 5 键 (C2 schema 化后纳入 baseline)
# ============================================================================


def test_export_duplicates_empty_envelope_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    """``GET /export`` 扫描结果为空列表时, ``data`` 顶层固定 5 键 (groups=[])。"""

    class _Scanner:
        async def get_duplicate_groups(self, task_id: Any = None) -> Any:  # noqa: ARG002
            return []  # 非 None → 走正路径; 空列表 → 无 group 导出

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/export?task_id=t1&format=json")
    assert response.status_code == 200, response.text
    payload = response.json()
    _assert_success_envelope(payload)
    _assert_data_keys(
        payload,
        {"export_time", "total_groups", "total_files", "total_reclaimable_size", "groups"},
    )
    assert payload["data"]["total_groups"] == 0
    assert payload["data"]["groups"] == []


# ============================================================================
# 19. Phase A drift-detection: 确认 `_StrictData(extra="forbid")` 真的拦住新增字段
# ============================================================================


def test_strict_data_forbids_unknown_fields() -> None:
    """Phase A 防护体检: ``*Data`` 模型看到未声明字段就必须 ValidationError。

    这个测试**明确证明** Pydantic v2 + ``_StrictData(extra="forbid")`` 真的
    在拦字段 drift。如果将来有人把 ``_StrictData`` 改回 ``extra="ignore"``,
    本测试会变红, 形成 CI 守门员。
    """
    from pydantic import ValidationError

    from services.dedup.api._schemas import MonitorConfigData

    # 合法 payload (三字段齐全) 应该通过
    MonitorConfigData(enabled=True, strategy="notify", score_threshold=0.8)

    # 多传一个 schema 没声明的字段 → 必须 ValidationError
    with pytest.raises(ValidationError) as exc_info:
        MonitorConfigData(
            enabled=True,
            strategy="notify",
            score_threshold=0.8,
            retention_days=30,  # 新增字段, handler 没同步到 schema 的典型 drift
        )
    # 确认错误指向 extra 字段 (Pydantic v2 错误类型是 extra_forbidden)
    errors = exc_info.value.errors()
    assert any(err["type"] == "extra_forbidden" for err in errors), f"expected at least one extra_forbidden error, got {[e['type'] for e in errors]}"
