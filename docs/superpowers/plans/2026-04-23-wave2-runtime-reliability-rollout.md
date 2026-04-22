# Wave 2 Runtime Reliability Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把“真实 integration test”与“异常三分法”从 spec 口径落成可执行实现：先建立 runtime policy registry 与结构化日志契约，再补齐 `share-entry / crawler-main-loop / notifier-worker / plugin-bootstrap / forward-bridge` 五条关键链的真 integration，并按稳定性分层接入 CI。

**Architecture:** 这份计划先处理运行时策略骨架，再处理链路测试，不会同时重写所有异常类或一次性清掉全仓 broad catch。执行顺序固定为“runtime policy registry -> 共享 boundary 字段 -> 两条优先 PR gate integration -> 三条 Main Full / Nightly integration -> CI 分层接入”，避免边写测试边改口径。

**Tech Stack:** Python 3.12, pytest, FastAPI, repo-local exception helpers, GitHub Actions YAML, Markdown docs

---

**Parent Spec:** `docs/superpowers/specs/2026-04-23-wave2-runtime-reliability-design.md`

**Machine Truth Source:** `tools/runtime_policy_targets.py`（本计划内新增）

**Environment Note:** 默认在 worktree 根目录执行；若当前 worktree 没有独立虚拟环境，统一使用仓库根的 `../../.venv/bin/python`。

## Scope Check

- 本计划只覆盖：
  - runtime policy registry
  - `error_category / error_class / handling_semantics` 结构化字段
  - 5 条真 integration 链路
  - CI 层级接入与回退
- 本计划明确不包含：
  - 全仓 `except Exception` 清零
  - 真实外部服务 E2E
  - 全面改造 exception class hierarchy
  - unrelated parser / dedup / dashboard 治理

## File Map

- Create: `tools/runtime_policy_targets.py`
  - runtime policy registry；承载 `error_category / error_class / handling_semantics / owner taxonomy / integration group`
- Create: `tests/contract/test_runtime_reliability_rollout_contract.py`
  - 锁 runtime policy registry、日志字段和 CI integration 分层。
- Create: `tests/unit/test_runtime_policy_fields.py`
  - 锁 `error_code / error_category / error_class / handling_semantics / failure_stage / trace_id` 结构化字段。
- Create: `tests/integration/test_crawler_main_loop_flow.py`
  - 新的真实 `crawler-main-loop` integration。
- Create: `tests/integration/test_plugin_bootstrap_flow.py`
  - 新的真实 `plugin-bootstrap` integration。
- Create: `tests/integration/test_forward_bridge_subscription_flow.py`
  - 新的真实 `forward-bridge` integration。
- Modify: `docs/EXCEPTION_HANDLING.md`
  - 发布异常三分法、owner taxonomy、日志字段与 CI 分层口径。
- Modify: `bootstrap/http_errors.py`
- Modify: `api/responses.py`
- Modify: `core/exceptions/runtime_template.py`
- Modify: `core/exceptions/db_handler.py`
- Modify: `core/http/exception_handler.py`
  - 共享 boundary 层结构化字段对齐；但 live API envelope 以 `bootstrap/http_errors.py -> api/responses.py` 为准。
- Modify: `tests/integration/test_tg_share_entry_flow.py`
  - 从“patch 私有 helper”改为“fake 外部端口”。
- Modify: `tg_bot/app/handlers_share.py`
  - share-entry 真 integration 的 public entry；如果需要补稳定注入 seam，允许在这里改。
- Modify: `crawler/runtime.py`
  - `crawler-main-loop` 的真实 public entry。
- Modify: `tests/integration/test_integration_webhook_e2e.py`
  - 收紧 notifier worker 的 retry / requeue / deadletter 真实链路。
- Modify: `api/webhook.py`
- Modify: `notifier/worker.py`
- Modify: `bootstrap/bootstrap_app_factory.py`
- Modify: `tests/unit/crawler/test_pr51_no_silent_fallbacks.py`
  - 锁 plugin bootstrap 的 required / optional 行为矩阵。
- Modify: `.github/workflows/ci.yml`
- Modify: `.github/workflows/ci-full.yml`
- Modify: `.github/workflows/ci-nightly.yml`
  - integration 分层接入与回退。

### Task 1: 先建 runtime policy registry，把三分法和 owner taxonomy 变成机器契约

**Files:**
- Create: `tools/runtime_policy_targets.py`
- Create: `tests/contract/test_runtime_reliability_rollout_contract.py`
- Modify: `docs/EXCEPTION_HANDLING.md`
- Test: `tests/contract/test_runtime_reliability_rollout_contract.py`

- [ ] **Step 1: 写失败 contract，锁住 error class、handling semantics 和 owner taxonomy**

在 `tests/contract/test_runtime_reliability_rollout_contract.py` 新建最小 contract：

```python
from tools.runtime_policy_targets import (
    ERROR_CATEGORY_MATRIX,
    ERROR_CLASS_MATRIX,
    HANDLING_SEMANTICS,
    ALLOWED_BROAD_CATCH_BOUNDARIES,
    FAIL_FAST_BOUNDARIES,
    OWNER_GROUPS,
    INTEGRATION_LANE_MATRIX,
    REAL_INTEGRATION_GROUPS,
)


def test_runtime_policy_registry_declares_three_error_classes() -> None:
    assert tuple(ERROR_CLASS_MATRIX) == (
        "预期降级异常",
        "兼容层兜底异常",
        "真故障异常",
    )


def test_runtime_policy_registry_declares_three_handling_semantics() -> None:
    assert tuple(HANDLING_SEMANTICS) == (
        "fail-fast",
        "degrade-with-log",
        "best-effort",
    )


def test_runtime_policy_registry_declares_error_categories_and_fail_fast_boundaries() -> None:
    assert "configuration" in ERROR_CATEGORY_MATRIX
    assert "database" in ERROR_CATEGORY_MATRIX
    assert "http_api" in FAIL_FAST_BOUNDARIES
    assert "db_write" in FAIL_FAST_BOUNDARIES
    assert tuple(ALLOWED_BROAD_CATCH_BOUNDARIES) == (
        "transport",
        "safe_context",
        "http_catch_all",
    )
    assert "db_write" not in ALLOWED_BROAD_CATCH_BOUNDARIES


def test_runtime_policy_registry_does_not_replace_path_level_broad_catch_baseline() -> None:
    source = Path("tools/runtime_policy_targets.py").read_text(encoding="utf-8")
    assert "broad_exception_paths.txt" not in source
    assert "test_no_broad_exception_outside_boundaries.py" not in source
    assert Path("tools/baselines/broad_exception_paths.txt").exists()
    assert Path("tests/contract/test_no_broad_exception_outside_boundaries.py").exists()


def test_runtime_policy_registry_declares_owner_taxonomy_for_real_integrations() -> None:
    assert OWNER_GROUPS["entry / router"]
    assert OWNER_GROUPS["workflow / orchestrator"]
    assert OWNER_GROUPS["adapter / infrastructure"]
    assert set(REAL_INTEGRATION_GROUPS) == {
        "share-entry",
        "crawler-main-loop",
        "notifier-worker",
        "plugin-bootstrap",
        "forward-bridge",
    }
    assert INTEGRATION_LANE_MATRIX["share-entry"] == "pr_gate_smoke"
    assert INTEGRATION_LANE_MATRIX["notifier-worker"] == "pr_gate_smoke"
    assert INTEGRATION_LANE_MATRIX["crawler-main-loop"] == "main_full"
    assert INTEGRATION_LANE_MATRIX["plugin-bootstrap"] == "main_full"
    assert INTEGRATION_LANE_MATRIX["forward-bridge"] == "main_full"
```

- [ ] **Step 2: 跑 contract，确认 registry 现在还不存在**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_runtime_reliability_rollout_contract.py
```

Expected:
- FAIL

- [ ] **Step 3: 做最小实现，建立 `tools/runtime_policy_targets.py` 并同步文档**

最小实现要求：

- `tools/runtime_policy_targets.py` 至少提供：
  - `ERROR_CLASS_MATRIX`
  - `HANDLING_SEMANTICS`
  - `ERROR_CATEGORY_MATRIX`
  - `OWNER_GROUPS`
  - `INTEGRATION_LANE_MATRIX`
  - `REAL_INTEGRATION_GROUPS`
  - `FAIL_FAST_BOUNDARIES`
  - `ALLOWED_BROAD_CATCH_BOUNDARIES`
  - `emit-integration-targets <lane>` CLI
- `ALLOWED_BROAD_CATCH_BOUNDARIES` 只表达 high-level boundary kinds，不接管 path-level broad catch baseline
- path-level broad catch 的唯一裁决继续留在：
  - `tests/contract/test_no_broad_exception_outside_boundaries.py`
  - `tools/baselines/broad_exception_paths.txt`
- `docs/EXCEPTION_HANDLING.md` 必须明确：
  - 三分法与三档策略的关系
  - 哪些 boundary 必须 `fail-fast`
  - `ALLOWED_BROAD_CATCH_BOUNDARIES` 只是 boundary taxonomy，不替代现有 baseline / contract
  - `share-entry / notifier-worker` 先落 `pr_gate_smoke`，`crawler-main-loop / plugin-bootstrap / forward-bridge` 先落 `main_full`
  - 真 integration 的 owner taxonomy

目标骨架参考：

```python
ERROR_CLASS_MATRIX = (
    "预期降级异常",
    "兼容层兜底异常",
    "真故障异常",
)

HANDLING_SEMANTICS = ("fail-fast", "degrade-with-log", "best-effort")

OWNER_GROUPS = {
    "entry / router": (...),
    "workflow / orchestrator": (...),
    "domain policy": (...),
    "adapter / infrastructure": (...),
    "state / persistence": (...),
}
```

- [ ] **Step 4: 复跑 contract，确认 registry 与文档口径一致**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_runtime_reliability_rollout_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交 runtime policy 基础设施**

```bash
git add \
  tools/runtime_policy_targets.py \
  tests/contract/test_runtime_reliability_rollout_contract.py \
  docs/EXCEPTION_HANDLING.md
git commit -m "feat(runtime): 建立运行时策略真相源"
```

### Task 2: 先把 live API / DB boundary 的结构化字段接上，别让 integration 测试还在打空气

**Files:**
- Create: `tests/unit/test_runtime_policy_fields.py`
- Modify: `tests/contract/test_exception_runtime_policy_contract.py`
- Modify: `bootstrap/http_errors.py`
- Modify: `api/responses.py`
- Modify: `core/exceptions/runtime_template.py`
- Modify: `core/exceptions/db_handler.py`
- Modify: `core/http/exception_handler.py`
- Test: `tests/unit/test_runtime_policy_fields.py`
- Neighbor test: `tests/unit/crawler/test_pr51_no_silent_fallbacks.py`
- Neighbor contract: `tests/contract/test_response_envelope_pr1_contract.py`
- Neighbor contract: `tests/contract/test_exception_runtime_policy_contract.py`

- [ ] **Step 1: 写失败 unit test，锁住结构化字段**

在 `tests/unit/test_runtime_policy_fields.py` 写失败测试：

```python
def test_runtime_policy_details_builder_keeps_fields_stable() -> None:
    details = build_runtime_policy_details(
        error_code="cfg.plugin.required_failed",
        error_category="configuration",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="plugin_bootstrap",
        trace_id="trace-1",
    )
    assert details["error_code"] == "cfg.plugin.required_failed"
    assert details["error_class"] == "真故障异常"
    assert details["handling_semantics"] == "fail-fast"


def test_error_response_exposes_runtime_policy_fields_in_live_api_envelope() -> None:
    response = error_response(
        code="cfg.plugin.required_failed",
        message="required plugin failed",
        trace_id="trace-2",
        details=build_runtime_policy_details(
            error_code="cfg.plugin.required_failed",
            error_category="configuration",
            error_class="真故障异常",
            handling_semantics="fail-fast",
            failure_stage="plugin_bootstrap",
            trace_id="trace-2",
        ),
        status_code=500,
    )
    body = json.loads(response.body)
    assert body["error"]["details"]["error_class"] == "真故障异常"
    assert body["error"]["details"]["handling_semantics"] == "fail-fast"


def test_runtime_policy_log_contract_keeps_structured_fields_in_live_boundaries(monkeypatch) -> None:
    fail_calls: list[dict[str, object]] = []
    monkeypatch.setattr("core.exceptions.db_handler._logger.fail", lambda *args, **kwargs: fail_calls.append(kwargs))
    monkeypatch.setattr("core.http.exception_handler._logger.fail", lambda *args, **kwargs: fail_calls.append(kwargs))
    trigger_db_boundary_failure()
    trigger_http_boundary_failure()
    assert fail_calls
    assert {"error_code", "error_category", "error_class", "handling_semantics", "failure_stage", "trace_id"} <= set(fail_calls[-1])
```

- [ ] **Step 2: 跑 unit test，确认现在还没有统一字段**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/test_runtime_policy_fields.py
```

Expected:
- FAIL

- [ ] **Step 3: 做最小实现，把共享 boundary 字段接上**

实现要求：

- `core/exceptions/runtime_template.py`
  - 提供统一 `build_runtime_policy_details(...)`
- `api/responses.py`
  - 作为 live API error envelope 出口，统一承接 `error_code / error_category / error_class / handling_semantics / failure_stage / trace_id`
- `bootstrap/http_errors.py`
  - `AppException` / catch-all handler 通过 `error_response(..., details=...)` 把 runtime policy 字段带到真实 API 响应
- `core/exceptions/db_handler.py`
  - DB retry / fail-fast 分支既要把字段带进异常，也要把 `error_code / error_category / error_class / handling_semantics / failure_stage / trace_id` 打进结构化日志
- `core/http/exception_handler.py`
  - 若仍作为共享模板保留，字段名必须与 live API envelope 一致，不允许另起一套口径
- `tests/contract/test_exception_runtime_policy_contract.py`
  - 追加 live boundary log contract，锁 `db_handler` / `http_exception_handler` 确实把同名 runtime policy 字段打进日志，而不是只存在响应体里

目标形态参考：

```python
return {
    "error_code": error_code,
    "error_category": error_category,
    "error_class": error_class,
    "handling_semantics": handling_semantics,
    "failure_stage": failure_stage,
    "trace_id": trace_id,
}
```

- [ ] **Step 4: 复跑 unit + 邻接 fail-fast 测试**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/test_runtime_policy_fields.py \
  tests/unit/crawler/test_pr51_no_silent_fallbacks.py \
  tests/contract/test_response_envelope_pr1_contract.py \
  tests/contract/test_exception_runtime_policy_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交共享 boundary 字段对齐**

```bash
git add \
  tests/unit/test_runtime_policy_fields.py \
  bootstrap/http_errors.py \
  api/responses.py \
  core/exceptions/runtime_template.py \
  core/exceptions/db_handler.py \
  core/http/exception_handler.py
git commit -m "refactor(runtime): 统一异常语义结构化字段"
```

### Task 3: 先补两条最值钱的真 integration，锁 `share-entry` 和 `crawler-main-loop`

**Files:**
- Modify: `tests/integration/test_tg_share_entry_flow.py`
- Create: `tests/integration/test_crawler_main_loop_flow.py`
- Modify: `tg_bot/app/handlers_share.py`
- Modify: `tg_bot/features/share/resolve_no_tmdb.py`
- Modify: `tg_bot/features/share/share_submit_workflow.py`
- Modify: `crawler/runtime.py`
- Modify: `crawler/service_loops.py`
- Modify: `crawler/service.py`
- Modify: `crawler/pipeline/run_job.py`
- Test: `tests/integration/test_tg_share_entry_flow.py`
- Test: `tests/integration/test_crawler_main_loop_flow.py`
- Neighbor test: `tests/unit/test_tg_share_entry_workflow.py`
- Neighbor test: `tests/unit/test_share_submit_workflow.py`

- [ ] **Step 1: 先把真 integration contract 写成失败测试**

要求：

- `share-entry`
  - 从 `handlers_share.run_share_urls()` 或同级 public entry 启动
  - 只 fake Telegram / TMDB / share resolver port
  - 不再 monkeypatch `_prepare_processing_message`、`_run_share_resolution`、`_emit_share_message`
- `crawler-main-loop`
  - 从 `crawler.runtime.run_once()` 启动
  - 只 fake queue / plugin I/O port / store
  - 不再 monkeypatch私有流程 helper

最小失败测试骨架：

```python
@pytest.mark.asyncio
async def test_share_entry_chain_uses_public_entry_and_only_fakes_ports(...) -> None:
    await handlers_share.run_share_urls(...)
    assert owner_trace["route"] == "share_entry"
    assert owner_trace["submit_owner"] == "share_submit_workflow"
    assert owner_trace["fallback_reply_code"] == "share_no_tmdb_fallback"
    assert emitted_texts


@pytest.mark.asyncio
async def test_crawler_main_loop_processes_job_through_public_loop(...) -> None:
    summary = await crawler_runtime.run_once(...)
    assert summary["processed"] == 1
    assert summary["failed"] == 0
    assert summary["stop_reason"] == "queue_empty"
    assert fake_store.stage_events == ["pick_job", "run_job", "mark_done"]


@pytest.mark.asyncio
async def test_crawler_main_loop_marks_failed_and_schedules_retry_on_runtime_error(...) -> None:
    summary = await crawler_runtime.run_once(...)
    assert summary["processed"] == 0
    assert summary["failed"] == 1
    assert summary["stop_reason"] in {"job_failed", "retry_scheduled"}
    assert fake_store.stage_events == ["pick_job", "run_job", "mark_failed", "schedule_retry"]
```

- [ ] **Step 2: 跑 integration，确认现有测试还不够真**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/integration/test_tg_share_entry_flow.py \
  tests/integration/test_crawler_main_loop_flow.py
```

Expected:
- FAIL
- 失败点应集中在“需要 fake 私有 helper 才能过”或“public entry 不暴露稳定断言面”

- [ ] **Step 3: 做最小实现，只补 public seam，不新造第二套 orchestrator**

实现要求：

- `tg_bot/app/handlers_share.py`
  - 保持 `run_share_urls()` 作为对外 public entry；如果需要注入 seam，只允许补稳定依赖注入点，不允许把测试重新引回私有 helper monkeypatch
- `ShareEntryTrace` 或同级稳定观测面必须承接：
  - `route == "share_entry"`
  - `submit_owner == "share_submit_workflow"`
  - `fallback_reply_code == "share_no_tmdb_fallback"`
  - 文本消息只断言“存在 fallback 文案”，不再发明 reply envelope / reply_code 外壳
- `tg_bot/features/share/resolve_no_tmdb.py`
  - 把外部 I/O seam 提升到可注入 port，不暴露私有 helper 给测试
- `tg_bot/features/share/share_submit_workflow.py`
  - 让 singleflight / emit / resolve port 可以从 gateway 注入
- `crawler/runtime.py`
  - 作为 `crawler-main-loop` 的真实 public entry；若需要注入 seam，优先在这里暴露稳定 `run_once(...)` 依赖注入点
- `crawler/service_loops.py` / `crawler/service.py`
  - 只在 public runtime entry 需要复用内部 helper 时做最小配套修改，不允许反客为主把测试入口重新拖回内部 loop helper
- `crawler/pipeline/run_job.py`
  - 只保留 pipeline 逻辑，不再让测试直接 patch 私有协调 helper
- `crawler-main-loop` 不允许只覆盖 happy path；至少要锁一条 `mark_failed / retry / backoff` failure path，避免“模块都通了，一出错就散架”

- [ ] **Step 4: 复跑两条真 integration**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/integration/test_tg_share_entry_flow.py \
  tests/integration/test_crawler_main_loop_flow.py \
  tests/unit/test_tg_share_entry_workflow.py \
  tests/unit/test_share_submit_workflow.py
```

Expected:
- PASS

- [ ] **Step 5: 提交第一批真 integration**

```bash
git add \
  tests/integration/test_tg_share_entry_flow.py \
  tests/integration/test_crawler_main_loop_flow.py \
  tg_bot/app/handlers_share.py \
  tg_bot/features/share/resolve_no_tmdb.py \
  tg_bot/features/share/share_submit_workflow.py \
  crawler/runtime.py \
  crawler/service_loops.py \
  crawler/service.py \
  crawler/pipeline/run_job.py
git commit -m "test(runtime): 补齐首批真实集成链路"
```

### Task 4: 补 `notifier-worker` 和 `plugin-bootstrap` 真 integration，并给 PR Gate 增加 targeted smoke 而不削现有覆盖

**Files:**
- Modify: `tests/integration/test_integration_webhook_e2e.py`
- Create: `tests/integration/test_plugin_bootstrap_flow.py`
- Modify: `api/webhook.py`
- Modify: `notifier/worker.py`
- Modify: `bootstrap/bootstrap_app_factory.py`
- Modify: `tests/unit/crawler/test_pr51_no_silent_fallbacks.py`
- Modify: `.github/workflows/ci.yml`
- Modify: `.github/workflows/ci-full.yml`
- Test: `tests/integration/test_integration_webhook_e2e.py`
- Test: `tests/integration/test_plugin_bootstrap_flow.py`
- Neighbor test: `tests/unit/test_runtime_probe_contract.py`

- [ ] **Step 1: 写失败 integration，锁 worker retry / deadletter 和 plugin optional/required 行为**

最小失败测试骨架：

```python
def test_notifier_worker_chain_requeues_then_deadletters_via_public_worker_summary(...) -> None:
    app = create_app()
    with TestClient(app) as client:
        response = client.post("/emby/webhook", json=payload)
        assert response.json()["data"]["status"] == "ACCEPTED"
        health = client.get("/health").json()["data"]
    worker = app.state.notifier_worker
    assert worker is app.state.notifier_worker
    assert health["worker"]["attempt_10m"] >= 1
    assert deadletter_records[-1]["reason"] == "max_retries_exceeded"


def test_plugin_bootstrap_required_vs_optional_paths_use_create_app_boundary(...) -> None:
    with pytest.raises(ConfigurationError):
        create_app()
    app = create_app()
    assert app.state.loaded_plugins == []
```

- [ ] **Step 2: 跑 integration / unit，确认现有行为锁不够完整**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/integration/test_integration_webhook_e2e.py \
  tests/integration/test_plugin_bootstrap_flow.py \
  tests/unit/crawler/test_pr51_no_silent_fallbacks.py
```

Expected:
- FAIL

- [ ] **Step 3: 做最小实现，补 worker public summary / event seam，并给 PR Gate 增加 targeted smoke**

实现要求：

- `tests/integration/test_integration_webhook_e2e.py`
  - 不再只断言 `status_code`
  - 通过 `api/webhook.py` public entry + `/health` worker block + deadletter side effect 断言 retry / requeue / deadletter 的运行时信号
- `api/webhook.py`
  - 保持公开返回面仍然是 `ACCEPTED / DUPLICATE`；如需补 test seam，只允许补 trace_id / correlation 的稳定获取入口，不允许直接把内部 helper 暴露给测试
- `notifier/worker.py`
  - 如需补观测，只允许沿用 `app.state.notifier_worker`、现有 metrics 和 `/health` worker block；不新造第二套 `runtime_summary()` 协议
- `bootstrap/bootstrap_app_factory.py`
  - required / optional plugin 的 fail-fast 与 degrade-with-log 走统一 runtime policy 字段
- `.github/workflows/ci.yml`
  - 不能继续使用裸 `pytest -q tests/integration`，否则新建的 `crawler-main-loop / plugin-bootstrap / forward-bridge` 测试会立刻误入 PR gate
  - 改为消费 `python -m tools.runtime_policy_targets emit-integration-targets pr_gate_smoke` 产出的显式文件列表：
    - `tests/integration/test_tg_share_entry_flow.py`
    - `tests/integration/test_integration_webhook_e2e.py`
  - `Run contract guardrail tests (PR gate)` 或同级固定 contract step 还必须显式纳入：
    - `tests/contract/test_runtime_reliability_rollout_contract.py`
    - `tests/contract/test_exception_runtime_policy_contract.py`
    这样 `tools/runtime_policy_targets.py`、`ci.yml`、`ci-full.yml` 的 lane 路由变更在 workflow-only / policy-only 变更下也会报警
- `.github/workflows/ci-full.yml`
  - 继续沿用现有 `integration_pytest_targets` plumbing，但输出必须改成 space-separated 显式文件路径，而不是带空格的 `-m "..."` marker 表达式
  - `Build pytest command` 需要消费 `python -m tools.runtime_policy_targets emit-integration-targets main_full` 产出的显式文件列表，至少覆盖：
    - `tests/integration/test_tg_share_entry_flow.py`
    - `tests/integration/test_integration_webhook_e2e.py`
    - `tests/integration/test_crawler_main_loop_flow.py`
    - `tests/integration/test_plugin_bootstrap_flow.py`
    - `tests/integration/test_forward_bridge_subscription_flow.py`
  - 不允许把 `main_full` 候选组直接混进 PR gate，也不允许让现有 shell planner 因带空格表达式拆参失败

- [ ] **Step 4: 复跑第一阶段 integration + workflow contract**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/integration/test_tg_share_entry_flow.py \
  tests/integration/test_integration_webhook_e2e.py \
  tests/integration/test_plugin_bootstrap_flow.py \
  tests/contract/test_runtime_reliability_rollout_contract.py \
  tests/unit/test_runtime_probe_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交 worker / plugin / PR gate 第一阶段**

```bash
git add \
  tests/integration/test_integration_webhook_e2e.py \
  tests/integration/test_plugin_bootstrap_flow.py \
  api/webhook.py \
  notifier/worker.py \
  bootstrap/bootstrap_app_factory.py \
  tests/unit/crawler/test_pr51_no_silent_fallbacks.py \
  .github/workflows/ci.yml \
  .github/workflows/ci-full.yml
git commit -m "ci(runtime): 接入首批真实集成门禁"
```

### Task 5: 补 `forward-bridge` 真 integration，并把剩余三组留在 Main Full / Nightly

**Files:**
- Create: `tests/integration/test_forward_bridge_subscription_flow.py`
- Modify: `forward_bridge/routes.py`
- Modify: `forward_bridge/routes_subscription.py`
- Modify: `forward_bridge/state.py`
- Modify: `forward_bridge/subscription_workflow.py`
- Modify: `forward_bridge/subscriptions_tasks.py`
- Modify: `.github/workflows/ci-full.yml`
- Modify: `.github/workflows/ci-nightly.yml`
- Modify: `tests/contract/test_runtime_reliability_rollout_contract.py`
- Test: `tests/integration/test_forward_bridge_subscription_flow.py`
- Neighbor test: `tests/unit/test_forward_bridge_subscription_workflow.py`

- [ ] **Step 1: 写失败 integration，锁 forward-bridge 的 public router / pending / status 链路**

```python
def test_forward_bridge_chain_runs_through_public_router_and_status_boundary(...) -> None:
    with TestClient(forward_routes.app) as client:
        accepted = client.post("/api/v1/subscribe/", json=payload, headers=headers)
        assert accepted.status_code == 200
        status = client.get(f"/api/v1/subscribe/media/{mediaid}", params={"season": 1}, headers=headers)
    assert status.status_code == 200
    assert bridge_trace["route"] == "forward_subscribe"
    assert bridge_trace["pending_state"] in {"accepted", "running", "done"}


def test_forward_bridge_invalid_tmdbid_returns_422_and_does_not_leave_pending(...) -> None:
    with TestClient(forward_routes.app) as client:
        response = client.post("/api/v1/subscribe/", json=invalid_payload, headers=headers)
    assert response.status_code == 422
    assert pending_keys == []
```

- [ ] **Step 2: 跑 integration / neighbor test，确认当前只有 unit coverage**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/integration/test_forward_bridge_subscription_flow.py \
  tests/unit/test_forward_bridge_subscription_workflow.py
```

Expected:
- FAIL

- [ ] **Step 3: 做最小实现，并把后三组保持在 Main Full / Nightly**

实现要求：

- `forward_bridge/routes.py`
  - 以 `app.include_router(...)` 组装出来的 FastAPI app 作为 integration public entry，不允许把测试降级成单独 workflow 单元调用
- `forward_bridge/routes_subscription.py`
  - 订阅 / 状态查询链路必须保留稳定 HTTP boundary：`POST /api/v1/subscribe/`、`GET /api/v1/subscribe/media/{mediaid}`
  - 至少覆盖一条 happy path 和一条 failure path（如 `invalid tmdbid -> 422` 或 pending 清理后的降级）
- `forward_bridge/state.py`
  - integration 必须观察 lifecycle / pending state，而不是只看 workflow 返回值
- `forward_bridge/subscription_workflow.py`
  - 如需补 summary，只能作为 router/public entry 背后的稳定观测面，不能取代 HTTP/router integration
- `forward_bridge/subscriptions_tasks.py`
  - 保持通过 router -> task -> workflow 链路进入，不允许测试直接拼私有 helper
- `.github/workflows/ci-full.yml`
  - 纳入：
    - `tests/integration/test_crawler_main_loop_flow.py`
    - `tests/integration/test_plugin_bootstrap_flow.py`
    - `tests/integration/test_forward_bridge_subscription_flow.py`
  - 通过 `python -m tools.runtime_policy_targets emit-integration-targets main_full` 产出的显式文件列表纳入，不允许用裸目录回归把 PR gate 和 Main Full 混成一锅
- `.github/workflows/ci-nightly.yml`
  - 全量 integration + contract 继续保留最终兜底
- `tests/contract/test_runtime_reliability_rollout_contract.py`
  - 锁 `PR Gate` targeted smoke 是 runtime-policy registry 发出的显式 file-target lane，而不是裸 `tests/integration`
  - 锁 `Main Full / Nightly` 的分层路由，以及 `forward-bridge` 通过 public router / pending / status boundary 进入

- [ ] **Step 4: 跑最终 runtime 回归**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_runtime_reliability_rollout_contract.py \
  tests/integration/test_tg_share_entry_flow.py \
  tests/integration/test_crawler_main_loop_flow.py \
  tests/integration/test_integration_webhook_e2e.py \
  tests/integration/test_plugin_bootstrap_flow.py \
  tests/integration/test_forward_bridge_subscription_flow.py \
  tests/unit/test_runtime_policy_fields.py \
  tests/unit/test_forward_bridge_subscription_workflow.py
```

Expected:
- PASS

- [ ] **Step 5: 提交 runtime reliability wave**

```bash
git add \
  tests/integration/test_forward_bridge_subscription_flow.py \
  forward_bridge/routes.py \
  forward_bridge/routes_subscription.py \
  forward_bridge/state.py \
  forward_bridge/subscription_workflow.py \
  forward_bridge/subscriptions_tasks.py \
  .github/workflows/ci-full.yml \
  .github/workflows/ci-nightly.yml \
  tests/contract/test_runtime_reliability_rollout_contract.py
git commit -m "test(runtime): 补齐运行时可靠性链路验证"
```
