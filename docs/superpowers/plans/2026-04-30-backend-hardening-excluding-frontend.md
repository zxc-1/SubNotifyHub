# Backend Hardening Excluding Frontend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不触碰前端的前提下，修复后端安全、运行时契约、任务状态、可观测性、数据库/CI 治理中的高风险问题，并把大模块拆分纳入可验证的渐进式路线。

**Architecture:** 先做安全与运行时缺陷热修，再补入口级 contract/property 测试，随后按模块拆分长文件和兼容边界，最后收敛配置、数据库、CI 与部署契约。每个任务独立验证，避免跨域并行写同一热点文件。

**Tech Stack:** Python 3.12、FastAPI、pytest、Hypothesis、Ruff、Pyright、SQLite/aiosqlite、Docker、SubNotifyHub guardrails

---

## Scope

排除范围：
- 不修改 `static/`
- 不修改 `templates/`
- 不处理前端 JS/CSS/UI 结构

主要写集：
- `admin/`
- `api/`
- `services/crawler/`
- `crawler/`
- `services/dedup/`
- `web_access/`
- `forward_bridge/`
- `notifier/`
- `tg_bot/`
- `application/usecases/share_resolver/`
- `settings/`
- `tg_bot/storage/`
- `crawler/db/`
- `core/storage/`
- `.github/workflows/`
- `tools/`
- `tests/`
- `docs/`

## Evidence Summary

- `admin/routes_crawler.py:235-273` 的订阅扫描接口缺少 `Depends(get_admin_user)`。
- `services/dedup/api/clean.py:46` 和 `services/dedup/api/clean.py:117` 调用 `cleaner.preview_clean(...)`，但 `services/dedup/services/cleaner.py` 只有 `_preview_clean(...)`。
- `services/dedup/services/cleaner.py:317-320` 在没有 115 操作客户端时模拟成功。
- 执行 Task 3 时额外发现 `services/dedup/stores/operation_log.py` 在没有 115 操作客户端时模拟撤销成功；已纳入 fail-closed 收口，失败撤销保留可重试状态。
- `web_access/service.py:26-33` 串行执行 `open_many()`，`max_per_host` 只出现在返回值中。
- `tg_bot/app/dispatch_message.py:159` 存在 `except Exception: pass`。
- `tg_bot/features/share/callbacks.py`、`application/usecases/share_resolver/hints/hints_support.py`、`tg_bot/app/dispatch_message.py` 是高复杂度热点。
- `.github/workflows/ci.yml` 已有 ruff、compileall、layering、modularity、swallowed exception、pyright、unit/contract/integration 守门。
- `.github/workflows/ci-nightly.yml` 已有 nightly unit/integration/contract/property 与 runtime baseline。

## Wave 0: Execution Rules

- [x] **Step 1: 开始前检查工作区**
  - Run: `git status --short`
  - Expected: 只记录当前已有脏文件；不要回滚用户改动。

- [x] **Step 2: 激活验证环境**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 --version`
  - Expected: 输出 Python 3.12。

- [x] **Step 3: 确认现有 guardrail 基线**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt`
  - Expected: PASS。

- [x] **Step 4: 确认现有静默异常扫描状态**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --brief`
  - Expected before fixes: 至少包含 `tg_bot/app/dispatch_message.py:159`。

## Wave 1: Security And Runtime Defects

### Task 0A: 建立全 Admin 路由鉴权白名单守门

**Files:**
- Create: `tests/contract/test_admin_auth_surface_contract.py`
- Modify: `admin/routes_pages.py`
- Modify: `admin/routes_ui.py`
- Modify: `admin/routes_crawler.py`

- [x] **Step 1: 写全 Admin route auth surface contract**
  - 扫描 `admin/routes*.py` 中所有 `router.get/post/put/patch/delete`。
  - 只允许显式白名单公开入口，例如 `/admin/login`、登录提交、登出、必要的根路径重定向。
  - 所有非白名单 `admin` route 必须满足：
    - 函数参数含 `Depends(get_admin_user)`；或
    - 函数体显式调用 `get_admin_user(request)`；或
    - router 级 `dependencies=[Depends(get_admin_user)]`。

```python
# tests/contract/test_admin_auth_surface_contract.py
from __future__ import annotations

import ast
from pathlib import Path


PUBLIC_ADMIN_ROUTES = {
    ("admin/routes_auth.py", "admin_login"),
    ("admin/routes_pages.py", "admin_login_page"),
    ("admin/routes_pages.py", "admin_logout_page"),
}


def test_admin_routes_require_auth_unless_explicitly_public() -> None:
    missing: list[str] = []
    for path in sorted(Path("admin").glob("routes*.py")):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        router_level_auth = "dependencies=[Depends(get_admin_user)]" in source
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            route_decorators = [
                decorator
                for decorator in node.decorator_list
                if isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr in {"get", "post", "put", "patch", "delete"}
            ]
            if not route_decorators:
                continue
            rel = path.as_posix()
            if (rel, node.name) in PUBLIC_ADMIN_ROUTES:
                continue
            segment = ast.get_source_segment(source, node) or ""
            has_auth = (
                router_level_auth
                or "Depends(get_admin_user)" in segment.split("):", 1)[0]
                or "get_admin_user(request)" in segment
            )
            if not has_auth:
                missing.append(f"{rel}:{node.lineno}:{node.name}")
    assert missing == []
```

- [x] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_admin_auth_surface_contract.py`
  - Expected before implementation: FAIL，当前至少会列出 `admin/routes_crawler.py:236` 等 6 个接口；还可能暴露 `admin/routes_pages.py` 的测试页和 `/api/ui_prefs` 等需要决策的公开面。

- [x] **Step 3: 明确公开白名单**
  - 对 `/admin/test*` 页面做决策：生产不需要则删除或加鉴权；需要保留则必须加鉴权。
  - 对 `/api/ui_prefs` 做决策：若含用户偏好或 session 语义，必须加鉴权；若确实公开，加入白名单并写明理由。
  - 白名单必须写在 contract 中，不能靠口头约定。

- [x] **Step 4: 给非白名单路由补鉴权**
  - 优先 router 级依赖。
  - 无法 router 级统一时，逐 handler 加 `Depends(get_admin_user)`。

- [x] **Step 5: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_admin_auth_surface_contract.py tests/unit/test_admin_legacy_page_redirects.py tests/unit/test_admin_iframe_subpages_smoke.py tests/unit/test_crawler_admin_chains_pr123.py`
  - Expected: PASS。

### Task 1: 收口 Admin Crawler 订阅扫描鉴权

**Files:**
- Modify: `admin/routes_crawler.py`
- Modify: `tests/unit/test_crawler_admin_chains_pr123.py`
- Create: `tests/contract/test_crawler_admin_auth_boundary.py`

- [x] **Step 1: 写未登录失败 contract**

```python
# tests/contract/test_crawler_admin_auth_boundary.py
from fastapi.testclient import TestClient

from app import app


def test_crawler_subscription_scan_routes_require_admin_login() -> None:
    client = TestClient(app)
    checks = [
        ("GET", "/admin/crawler/subscriptions/scan_status"),
        ("POST", "/admin/crawler/subscriptions/scan_now"),
        ("POST", "/admin/crawler/subscriptions/sub-1/run_now"),
        ("GET", "/admin/crawler/subscription_scans"),
        ("GET", "/admin/crawler/subscription_scans/scan-1"),
        ("GET", "/admin/crawler/subscription_scans/scan-1/tasks"),
    ]
    for method, path in checks:
        response = client.request(method, path)
        assert response.status_code == 401, path
```

- [x] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_crawler_admin_auth_boundary.py`
  - Expected before implementation: FAIL，至少一个路径未返回 401。

- [x] **Step 3: 给 6 个 handler 增加 `_user: str = Depends(get_admin_user)`**
  - 修改 `subscription_scan_status`
  - 修改 `subscription_scan_now`
  - 修改 `subscription_run_now`
  - 修改 `list_subscription_scans`
  - 修改 `get_subscription_scan`
  - 修改 `list_subscription_scan_tasks`

- [x] **Step 4: 保留已登录 happy path**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_admin_chains_pr123.py tests/contract/test_crawler_admin_auth_boundary.py`
  - Expected: PASS。

- [x] **Step 5: 静态检查**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m ruff check admin/routes_crawler.py tests/unit/test_crawler_admin_chains_pr123.py tests/contract/test_crawler_admin_auth_boundary.py`
  - Expected: PASS。

### Task 2: 修复 Dedup 清理预览公开契约

**Files:**
- Modify: `services/dedup/services/cleaner.py`
- Modify: `services/dedup/api/clean.py`
- Modify: `services/dedup/services/batch_ops.py`
- Modify: `tests/property/test_cleaner.py`
- Create: `tests/unit/test_dedup_clean_api.py`

- [x] **Step 1: 写 cleaner 公开契约测试**

```python
import pytest

from services.dedup.models.clean import CleanRequest
from services.dedup.services.cleaner import Cleaner


@pytest.mark.asyncio
async def test_cleaner_preview_clean_is_public_contract() -> None:
    cleaner = Cleaner()
    result = await cleaner.preview_clean(CleanRequest(file_ids=["missing"], action="trash"))
    assert result.is_dry_run is True
    assert result.skipped_count == 1
```

- [x] **Step 2: 写 API dry-run 测试**
  - 在 `tests/unit/test_dedup_clean_api.py` 中覆盖 `/clean` with `dry_run=true` 与 `/clean/preview`。
  - 断言不会出现 `AttributeError: 'Cleaner' object has no attribute 'preview_clean'`。

- [x] **Step 3: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_cleaner.py tests/unit/test_dedup_clean_api.py`
  - Expected before implementation: FAIL，原因是缺少 `preview_clean`。

- [x] **Step 4: 在 `Cleaner` 增加公开方法**

```python
async def preview_clean(
    self,
    request: CleanRequest,
    file_cache: Optional[Dict[str, MediaFile]] = None,
) -> CleanResult:
    if file_cache:
        self._file_cache.update(file_cache)
    return await self._preview_clean(request)
```

- [x] **Step 5: 让 `clean_files()` 的 dry-run 分支调用公开方法**
  - 把 `return await self._preview_clean(request)` 改为 `return await self.preview_clean(request)`。

- [x] **Step 6: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_cleaner.py tests/unit/test_dedup_clean_api.py tests/unit/test_dedup_scan_api_live_imports_pr72.py`
  - Expected: PASS。

### Task 3: 收紧 Dedup 真执行语义，移除隐式模拟成功

**Files:**
- Modify: `services/dedup/services/cleaner.py`
- Modify: `services/dedup/services/file_ops.py`
- Modify: `services/dedup/bootstrap.py`
- Modify: `tests/property/test_cleaner.py`
- Modify: `tests/property/test_file_ops.py`

- [x] **Step 1: 写缺少 115 客户端时 fail-closed 测试**
  - `Cleaner.clean_files(CleanRequest(..., dry_run=False))` 在 `_cloud115_ops is None` 时应返回失败文件，不增加 `success_count`。
  - `move` 操作缺少 `target_dir` 时应失败，不允许成功。

- [x] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_cleaner.py tests/property/test_file_ops.py`
  - Expected before implementation: FAIL，旧测试或旧实现仍把模拟成功当成功。

- [x] **Step 3: 修改 `_execute_clean()`**
  - `_cloud115_ops is None` 时返回 `False`。
  - 日志使用 warn/detail 标明 `cloud115_client_missing`。
  - 不允许非 dry-run 静默模拟成功。

- [x] **Step 4: 修改 `file_ops.py` 中单文件清理语义**
  - 缺少 `ops`、缺少 `target_dir`、无效 `target_dir` 都明确失败。
  - 如需模拟，只允许显式配置开关，例如 `DEDUP_ALLOW_SIMULATED_CLEAN=true`，并在响应中标注 `simulated=true`。

- [x] **Step 5: 更新旧 property 测试合同**
  - `tests/property/test_file_ops.py` 中把“无 ops 成功”改成“无 ops 失败”。
  - 保留 dry-run 成功预览语义。

- [x] **Step 6: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_cleaner.py tests/property/test_file_ops.py`
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m ruff check services/dedup/services/cleaner.py services/dedup/services/file_ops.py services/dedup/bootstrap.py tests/property/test_cleaner.py tests/property/test_file_ops.py`
  - Expected: PASS。

## Wave 2: Concurrency, State, And API Contracts

### Task 4: 给 WebAccess `open_many()` 增加真实并发限流和异常聚合

**Files:**
- Modify: `web_access/service.py`
- Create: `tests/unit/web_access/test_service.py`

- [x] **Step 1: 写同 host 并发上限测试**
  - 构造 fake gateway，记录同一 hostname 的最大并发数。
  - `GatewayService(max_per_host=2).open_many([...same host...])` 的最大并发不得超过 2。

- [x] **Step 2: 写结果顺序测试**
  - fake gateway 让后提交请求先返回。
  - 断言 `results` 顺序仍等于输入 URL 顺序。

- [x] **Step 3: 写单请求异常隔离测试**
  - fake gateway 对一个 URL 抛异常。
  - 断言 `open_many()` 返回 `failed=1`，其他 URL 仍执行完成。

- [x] **Step 4: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_service.py`
  - Expected before implementation: FAIL。

- [x] **Step 5: 实现 semaphore 限流**
  - 将 `requests` 物化为列表。
  - 使用每个 host 一个 `asyncio.Semaphore(self.max_per_host)`。
  - 使用 `asyncio.gather()` 并保持索引排序。
  - 将异常转换成失败结果，不中断整批。

- [x] **Step 6: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_service.py tests/unit/web_access/test_gateway.py`
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m ruff check web_access/service.py tests/unit/web_access/test_service.py`
  - Expected: PASS。

### Task 5: 统一 ForwardBridge 取消订阅调度失败合同

**Files:**
- Modify: `forward_bridge/routes_subscription.py`
- Modify: `tests/integration/test_forward_bridge_subscription_flow.py`
- Modify: `tests/unit/test_forward_bridge_route_delegation_prb.py`

- [x] **Step 1: 写取消订阅调度失败测试**
  - 模拟 background task 创建失败。
  - 断言响应为 500。
  - 断言 pending 状态被清理。
  - 断言响应包含 runtime policy 字段。

- [x] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_forward_bridge_subscription_flow.py tests/unit/test_forward_bridge_route_delegation_prb.py`
  - Expected before implementation: FAIL，旧行为返回 `accepted`。

- [x] **Step 3: 对齐订阅失败路径**
  - 在取消订阅调度失败时清理 pending。
  - 返回 `500`。
  - 复用订阅接口已有 runtime policy response 结构。

- [x] **Step 4: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_forward_bridge_subscription_flow.py tests/unit/test_forward_bridge_route_delegation_prb.py`
  - Expected: PASS。

### Task 6: 修复 ForwardBridge stale-cache exists 分支和 season 协调

**Files:**
- Modify: `forward_bridge/subscription_workflow.py`
- Modify: `forward_bridge/subscription_state_repo.py`
- Modify: `forward_bridge/mediahelp_subscription_gateway.py`
- Modify: `tests/unit/test_forward_bridge_subscription_workflow.py`

- [x] **Step 1: 写 stale-cache exists 测试**
  - 场景：本地缓存读取超时或 miss。
  - 请求：TV season 订阅。
  - 远端 create 返回 `exists`。
  - 断言必须 refresh remote state 并确认请求 season 已存在或执行补齐。

- [x] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_subscription_workflow.py`
  - Expected before implementation: FAIL。

- [x] **Step 3: 修改 exists 分支**
  - `exists` 不直接视作成功。
  - 强制 refresh。
  - re-read subscription state。
  - 对 TV season 执行 reconcile。

- [x] **Step 4: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_subscription_workflow.py tests/property/test_forward_properties.py`
  - Expected: PASS。

### Task 7: 给 ForwardBridge 状态接口补显式 pending 状态

**Files:**
- Modify: `forward_bridge/routes_subscription.py`
- Create: `tests/unit/test_forward_bridge_subscription_status.py`

- [x] **Step 1: 写状态合同测试**
  - `pending_subscribe` 返回 `subscribed=true` 兼容字段，同时返回 `status="pending_subscribe"`。
  - `pending_unsubscribe` 返回 `status="pending_unsubscribe"`。
  - 已完成订阅返回 `status="subscribed"`。
  - 未订阅返回 `status="not_subscribed"`。

- [x] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_subscription_status.py`
  - Expected before implementation: FAIL。

- [x] **Step 3: 修改状态响应**
  - 保留旧字段 `subscribed`。
  - 新增显式 `status`。
  - 不破坏现有调用方。

- [x] **Step 4: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_subscription_status.py tests/unit/test_forward_bridge_subscription_facades.py`
  - Expected: PASS。

## Wave 3: Notification And Bot Reliability

### Task 8: Notifier 补偿策略收口与观测统一

**Files:**
- Modify: `notifier/worker.py`
- Modify: `notifier/worker_retry.py`
- Modify: `notifier/worker_deadletter.py`
- Modify: `notifier/worker_runtime_flow.py`
- Modify: `tests/unit/test_notifier_pipeline_pr6.py`
- Modify: `tests/integration/test_notifier_worker_runtime_flow.py`

- [x] **Step 1: 写补偿路径字段测试**
  - 覆盖 `enqueue_drop`、`queue_full_timeout`、`handler_non_retryable`、`max_retries_exceeded`、`deadletter_write_failed`。
  - 断言 deadletter 或 metrics 包含统一字段 `failure_stage`。

- [x] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_pipeline_pr6.py tests/integration/test_notifier_worker_runtime_flow.py`
  - Expected before implementation: FAIL 或缺少新字段断言。

- [x] **Step 3: 增加统一 failure stage helper**
  - 不改变 worker 主流程语义。
  - 统一 reason、metric name、deadletter 字段来源。

- [x] **Step 4: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_pipeline_pr6.py tests/integration/test_notifier_worker_runtime_flow.py`
  - Expected: PASS。

### Task 9: Notifier 异常分类与可重试决策细化

**Files:**
- Modify: `notifier/errors.py`
- Modify: `notifier/worker.py`
- Create: `tests/unit/test_notifier_retry_policy.py`

- [x] **Step 1: 写 retry policy 参数化测试**
  - `RetryableNotifyError` 可重试。
  - HTTP 429/5xx 可重试。
  - payload parse 错误不可重试。
  - permanent integration 错误不可重试。
  - unknown 默认走保守策略并记录分类。

- [x] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_retry_policy.py`
  - Expected before implementation: FAIL。

- [x] **Step 3: 引入细分类别**
  - `transient_upstream`
  - `rate_limit`
  - `local_io`
  - `payload_parse`
  - `permanent_integration`
  - `unknown`

- [x] **Step 4: 从分类派生 retry decision**
  - 不再在 worker 中直接写死 `category == "network"`。

- [x] **Step 5: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_retry_policy.py tests/unit/test_notifier_pipeline_pr6.py`
  - Expected: PASS。

### Task 10: 清理 TG Bot 消息入口静默 fallback

**Files:**
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tests/unit/test_dispatch_message_exception_policy_r4_contract.py`
- Modify: `tests/unit/test_app_dispatch_message_live_helpers_pr106.py`

- [x] **Step 1: 写 `_parsed_to_legacy_dict()` fallback 观测测试**
  - 构造 `parsed.to_legacy_dict()` 抛异常。
  - 断言返回 fallback dict。
  - 断言记录 `warn_once` 或等价 owner warning。

- [x] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dispatch_message_exception_policy_r4_contract.py tests/unit/test_app_dispatch_message_live_helpers_pr106.py`
  - Expected before implementation: FAIL，当前异常被 `pass`。

- [x] **Step 3: 替换 `except Exception: pass`**
  - 捕获异常后记录结构化 warning。
  - 保持 fallback 兼容行为。
  - 不扩大异常吞咽范围。

- [x] **Step 4: 复跑静默异常扫描**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --brief`
  - Expected: 不再报告 `tg_bot/app/dispatch_message.py:159 - except Exception: pass`。

- [x] **Step 5: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dispatch_message_exception_policy_r4_contract.py tests/unit/test_app_dispatch_message_live_helpers_pr106.py`
  - Expected: PASS。

### Task 11: 抽离 TG Bot pending rule 消息流程

**Files:**
- Modify: `tg_bot/app/dispatch_message.py`
- Create: `tg_bot/app/message_pending_rule_flow.py`
- Modify: `tests/unit/test_app_dispatch_message_direct_pending_rule_storage_pr134.py`

- [x] **Step 1: 写 owner delegation 测试**
  - 断言 pending rule 场景由 `message_pending_rule_flow` 处理。
  - 断言 `dispatch_message.py` 保留入口行为。

- [x] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatch_message_direct_pending_rule_storage_pr134.py`
  - Expected before implementation: FAIL 或源码结构断言失败。

- [x] **Step 3: 抽离 pending rule helper**
  - 移动上下文装配、验证、更新、面板刷新逻辑。
  - 保持 public entry signature 不变。

- [x] **Step 4: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatch_message_direct_pending_rule_storage_pr134.py tests/unit/test_app_dispatch_message_live_router_pr101.py`
  - Expected: PASS。

### Task 12: 拆分 Share Callback 后台 stage 并显式化失败契约

**Files:**
- Modify: `tg_bot/features/share/callbacks.py`
- Create: `tg_bot/features/share/callback_commit_stages.py`
- Create: `tg_bot/features/share/callback_runtime.py`
- Modify: `tests/unit/test_share_callbacks_dependency_registry.py`
- Modify: `tests/integration/test_tg_share_entry_flow.py`
- Modify: `tests/unit/test_share_submit_workflow.py`

- [x] **Step 1: 写 stage 失败契约测试**
  - 115 Cookie 缺失：`degraded_continue`。
  - share 签名不一致：`user_visible_fail`。
  - TMDB detail timeout：`degraded_continue` 并记录 stage。
  - persist share mapping 失败：`hard_fail`。
  - title/series mapping 失败：`degraded_continue`。

- [x] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_submit_workflow.py tests/unit/test_share_callbacks_dependency_registry.py`
  - Expected before implementation: FAIL。

- [x] **Step 3: 抽离 commit stages**
  - 从 `callbacks.py` 移出 115 scan、TMDB detail、persist mapping、subscribe finalize。
  - `callbacks.py` 保留 callback entry 和轻 orchestration。

- [x] **Step 4: 保持 dependency registry 契约**
  - 不 eager import 重模块。
  - 不把 compat seam 塞回 owner。

- [x] **Step 5: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_dependency_registry.py tests/unit/test_share_submit_workflow.py tests/integration/test_tg_share_entry_flow.py`
  - Expected: PASS。

## Wave 4: Share Resolver And Configuration Structure

### Task 13: 按阶段拆分 Share Resolver `hints_support`

**Files:**
- Modify: `application/usecases/share_resolver/hints/hints_support.py`
- Create: `application/usecases/share_resolver/hints/hints_message_state.py`
- Create: `application/usecases/share_resolver/hints/hints_share_evidence.py`
- Create: `application/usecases/share_resolver/hints/hints_query_resolution.py`
- Create: `application/usecases/share_resolver/hints/hints_episode_metrics.py`
- Modify: `tests/property/test_hints_refactor_properties.py`
- Modify: `tests/unit/test_hints_support_helper_owner_pr291.py`

- [x] **Step 1: 写 helper owner 结构测试**
  - `hints_support.py` 保留 `_build_hint_pack_impl()`。
  - `hints_support.py` 不新增新的大块计算函数。
  - `_warn_hints_support()` 仍是统一 warning 入口。

- [x] **Step 2: 写 helper-level 行为测试**
  - `share_title` CJK 优先级。
  - `video_files.size` 非法时降级为 0。
  - `count_mismatch` 对 evidence level 的降级。
  - 单视频 movieish 场景提升到 `L2:single_video`。

- [x] **Step 3: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_hints_refactor_properties.py tests/unit/test_hints_support_helper_owner_pr291.py`
  - Expected before implementation: FAIL 或结构断言未满足。

- [x] **Step 4: 逐段抽离 helper**
  - message state 到 `hints_message_state.py`。
  - evidence collection 到 `hints_share_evidence.py`。
  - title/year resolution 到 `hints_query_resolution.py`。
  - episode/evidence level 到 `hints_episode_metrics.py`。

- [x] **Step 5: 保持外部 dict 契约不变**
  - 不改外部字段名。
  - 不改 hint 顺序。
  - 不改 degraded log owner。

- [x] **Step 6: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_hints_refactor_properties.py tests/unit/test_hints_support_helper_owner_pr291.py tests/unit -k "hints_support or pre_resolve"`
  - Expected: PASS。

### Task 14: 拆分 `settings/base.py` 职责

**Files:**
- Modify: `settings/base.py`
- Modify: `settings/all.py`
- Create: `settings/core.py`
- Create: `settings/admin.py`
- Create: `settings/webhook.py`
- Modify: `tests/contract/test_database_config_properties.py`
- Modify: `tests/unit/test_settings_and_notifier_package_live_exports_pr65.py`

- [x] **Step 1: 写 settings 聚合契约测试**
  - `settings/all.py` 仍导出完整 Settings。
  - 现有 env key 兼容。
  - `settings/runtime.py` 原子 swap 语义不变。

- [x] **Step 2: 运行测试，确认当前行为基线**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_settings_and_notifier_package_live_exports_pr65.py tests/contract/test_database_config_properties.py`
  - Expected before implementation: PASS。

- [x] **Step 3: 拆分核心 mixin**
  - `settings/core.py` 放跨域核心字段。
  - `settings/admin.py` 放 admin/session/password 相关字段。
  - `settings/webhook.py` 放 webhook/IP allowlist 相关字段。
  - `settings/base.py` 保留兼容聚合或薄基类。

- [x] **Step 4: 保持 env 和 validator 兼容**
  - 不改已有环境变量名。
  - URL/list parser validator 下沉到对应域。

- [x] **Step 5: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_settings_and_notifier_package_live_exports_pr65.py tests/contract/test_database_config_properties.py`
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m ruff check settings tests/unit/test_settings_and_notifier_package_live_exports_pr65.py tests/contract/test_database_config_properties.py`
  - Expected: PASS。

## Wave 5: Database, CI, And Deployment Governance

### Task 14A: 建立全仓 fail-open / best-effort / accepted 风险分级台账

**Files:**
- Create: `docs/superpowers/specs/2026-04-30-backend-fail-open-risk-register.md`
- Create: `tests/contract/test_backend_fail_open_risk_register.py`
- Modify: `tools/guardrail_manifest.py`
- Modify: `tools/guardrail_targets.py`

- [x] **Step 1: 生成初始风险台账**
  - 扫描以下模式：
    - `except Exception`
    - `pass`
    - `suppress(`
    - `best-effort`
    - `fail-open`
    - `degrade`
    - `accepted`
    - `create_task_logged`
    - `asyncio.create_task`
    - `模拟成功`
    - `模拟清理`
  - 对每个命中点归类为：
    - `critical_fail_closed_required`：涉及删除、写入、鉴权、订阅状态、外部任务提交。
    - `degrade_with_log_allowed`：用户可见降级或日志可追踪，不改变关键事实。
    - `best_effort_allowed`：审计、指标、UI 回刷、缓存清理等非关键步骤。
    - `legacy_compat_temporary`：兼容胶水，必须有 owner 和迁移计划。

- [x] **Step 2: 写 risk register contract**
  - 所有 `critical_fail_closed_required` 必须有对应测试或计划任务。
  - 所有 `legacy_compat_temporary` 必须有 owner、到期条件、验证命令。
  - 新增 `except Exception: pass` 一律失败。
  - 新增 `accepted` 响应必须证明后台任务已成功调度，或返回明确 `pending/failed` 状态。

- [x] **Step 3: 运行测试，确认当前先红或台账待补**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_backend_fail_open_risk_register.py`
  - Expected before register completion: FAIL。

- [x] **Step 4: 把本计划已覆盖风险登记到台账**
  - `admin/routes_crawler.py` 未鉴权：`critical_fail_closed_required`。
  - `services/dedup/services/cleaner.py` 模拟成功：`critical_fail_closed_required`。
  - `services/dedup/services/file_ops.py` 模拟清理/缺 target_dir 成功：`critical_fail_closed_required`。
  - `forward_bridge/routes_subscription.py` 调度失败仍 accepted：`critical_fail_closed_required`。
  - `web_access/service.py` 限流声明未落实：`degrade_with_log_allowed` 或 `contract_mismatch`。
  - `tg_bot/app/dispatch_message.py:159`：`critical_observability_gap`。

- [x] **Step 5: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_backend_fail_open_risk_register.py`
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --summary`
  - Expected: PASS；台账覆盖新增风险，静默异常无新增。

### Task 15: 强化 SQLite 迁移与配置可观测性

**Files:**
- Modify: `settings/database.py`
- Modify: `tg_bot/storage/schema_runtime.py`
- Modify: `crawler/db/sqlite.py`
- Modify: `tests/unit/test_storage_migration_registry.py`
- Modify: `tests/unit/test_sqlite_exception_policy_r4_contract.py`
- Modify: `tests/contract/test_database_config_properties.py`

- [x] **Step 1: 写数据库配置失败可观测测试**
  - 非法 `DB_BUSY_TIMEOUT` 应回退默认值并记录 warning。
  - WAL 设置失败应保留基础可用性并记录 warning。
  - migration registry 中新增域必须来自对应 domain owner。

- [x] **Step 2: 运行测试，确认当前基线**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_sqlite_exception_policy_r4_contract.py tests/contract/test_database_config_properties.py`
  - Expected: PASS 或新增断言先红。

- [x] **Step 3: 补结构化诊断字段**
  - `settings/database.py` 记录 env key、parse error、fallback value。
  - `tg_bot/storage/schema_runtime.py` 记录 migration group。
  - `crawler/db/sqlite.py` 记录 SQLite capability check 失败原因。

- [x] **Step 4: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_sqlite_exception_policy_r4_contract.py tests/contract/test_database_config_properties.py`
  - Expected: PASS。

### Task 16: 收敛 CI guardrail 与热点治理

**Files:**
- Modify: `tools/guardrail_targets.py`
- Modify: `tools/guardrail_manifest.py`
- Modify: `.github/workflows/ci.yml`
- Modify: `.github/workflows/ci-full.yml`
- Modify: `.github/workflows/ci-nightly.yml`
- Modify: `tests/unit/tools/test_check_tree_clean_modes.py`
- Create: `tests/contract/test_backend_hardening_guardrails.py`

- [x] **Step 1: 写 guardrail contract**
  - Admin crawler auth boundary test 必须进 PR gate contract surface。
  - swallowed exception scan 不能只 changed-only 掩盖主线已知问题。
  - strict hotspots 包含 `tg_bot/app/dispatch_message.py`、`tg_bot/features/share/callbacks.py`、`application/usecases/share_resolver/hints/hints_support.py`。

- [x] **Step 2: 运行测试，确认当前先红或记录现状**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_backend_hardening_guardrails.py tests/unit/tools/test_check_tree_clean_modes.py`
  - Expected before implementation: 可能 FAIL，取决于 manifest 当前是否覆盖这些目标。

- [x] **Step 3: 更新 guardrail manifest**
  - 不把全量 property 放入 PR gate。
  - 将安全/运行时 contract 放入快速路径。
  - 保持 nightly 承担全量 property、runtime baseline、phase3 pyright。

- [x] **Step 4: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_backend_hardening_guardrails.py`
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --summary`
  - Expected: PASS；静默异常扫描无新增失败。

### Task 17: 澄清 APP_ROLE、probe 与 compose 契约

**Files:**
- Modify: `docs/docker-build.md`
- Modify: `docker-compose.split.yaml`
- Modify: `tests/unit/test_docker_split_deployment_static.py`
- Modify: `tests/contract/test_runtime_delivery_single_container_contract.py`

- [x] **Step 1: 写 split compose healthcheck 合同测试**
  - `all` 单容器使用 `/readyz`。
  - `api` split 样例若保留 `/health`，文档必须标明兼容视图。
  - `worker` split 样例使用最小 `/health`。

- [x] **Step 2: 运行测试，确认当前先红或记录现状**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_docker_split_deployment_static.py tests/contract/test_runtime_delivery_single_container_contract.py`
  - Expected: PASS 或新增文档断言先红。

- [x] **Step 3: 更新文档和 compose 注释**
  - 明确 `APP_ROLE=all/api/worker` 探针矩阵。
  - 明确 split compose 是历史/兼容部署样例。

- [x] **Step 4: 复跑验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_docker_split_deployment_static.py tests/contract/test_runtime_delivery_single_container_contract.py`
  - Expected: PASS。

## Global Verification

- [x] **Step 1: 定向模块验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_crawler_admin_auth_boundary.py tests/property/test_cleaner.py tests/unit/test_dedup_clean_api.py tests/unit/web_access/test_service.py`

- [x] **Step 2: 后端热点验证**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_pipeline_pr6.py tests/integration/test_notifier_worker_runtime_flow.py tests/unit/test_dispatch_message_exception_policy_r4_contract.py tests/property/test_hints_refactor_properties.py`

- [x] **Step 3: Guardrails**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt`
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity`
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --summary`
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m ruff check admin services web_access forward_bridge notifier tg_bot application settings tests`

- [x] **Step 4: Smoke suites**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit tests/contract`
  - Run when time allows: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration tests/property`

## Stop Conditions

- 任何任务需要修改 `static/` 或 `templates/`，立即停止。
- 任何任务需要回滚用户已有改动，立即停止。
- 两个并行任务同时需要修改同一文件，立即停止并串行化。
- 修改 `tools/baselines/*`、`tools/guardrail_targets.py`、`.github/workflows/*` 时必须单独提交，禁止和业务修复混在一起。
- `settings/runtime.py` 原子 reload 语义发生变化时立即停止。
- Share Resolver property tests 出现 hint 顺序、evidence level 或 degraded log owner 变化时立即停止。

## Suggested Execution Order

1. Task 0A：全 Admin 路由鉴权白名单守门。
2. Task 1：Admin Crawler 鉴权。
3. Task 2：Dedup `preview_clean` 公开契约。
4. Task 3：Dedup 非 dry-run fail-closed。
5. Task 10：TG Bot 静默异常清理。
6. Task 14A：全仓 fail-open / best-effort / accepted 风险分级台账。
7. Task 4：WebAccess 并发限流。
8. Task 5-7：ForwardBridge 状态与订阅合同。
9. Task 8-9：Notifier 可观测性与 retry policy。
10. Task 11-13：TG/Share Resolver 热点拆分。
11. Task 14-17：Settings、数据库、CI、部署治理。

## Notes For Subagents

- 每个 Task 使用独立子代理执行，除非文件写集冲突。
- Task 0A、Task 1、Task 2、Task 3、Task 10、Task 14A 可并行度低，建议主代理串行审查后再开下一个。
- Task 4 与 Task 8 可以并行，因为写集独立。
- Task 11 与 Task 12 不要并行，它们都触及 TG Bot 入口与 share callback 契约。
- Task 15、Task 16、Task 17 是治理任务，建议放在业务热修全部完成后执行。
