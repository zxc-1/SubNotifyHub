# Hotspot Governance 0406 Follow-up Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不改写 `0405` 主线总纲的前提下，把 `0406` 的两段代码修正内容收进一份正式 plan：第一执行带处理 `Crawler Pipeline`、`TG 分享入口`、`Cloak Backend`，第二执行带处理 `NQ-01 ~ NQ-10` next-wave 修正包。

**Architecture:** 本计划只保留一个正式执行入口，但内部明确分成两段。第一段处理已升格的 follow-up 热点，统一采用“先行为锁、再 owner 收口”的两步法；第二段吸收原 `NQ-01 ~ NQ-10` consolidated rollout，把影子实现清退、交互工作流测试锁、TMDB 深水区治理、dashboard degraded-path 和后台任务拆分继续保留在同一份正式 plan 里。执行时统一配合 `@superpowers:test-driven-development` 与 `@superpowers:verification-before-completion`；合并的是入口，不是写集，代码仍必须按子域拆分 PR。

**Tech Stack:** Python 3.12, FastAPI, pytest, Ruff, Pyright, repo-local guardrails scripts

---

## Scope

- 主线真相源仍然是：
  - `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
  - `docs/superpowers/plans/2026-04-05-hotspot-governance-rollout.md`
- 本计划是合法的 follow-up implementation plan，不是第二套主计划。
- 默认在仓库根目录执行，命令默认使用 `.venv/bin/python3.12`。
- 本计划统一收口 `0406` 的两段代码修正内容：
  - 升格热点波次：`Crawler Pipeline`、`TG 分享入口`、`Cloak Backend`
  - next-wave 修正包：`NQ-01 ~ NQ-10`
- 所有任务都必须遵守：
  - 先红测，再最小实现，再回归，再提交
  - 不借拆分之名把新逻辑继续灌回旧热点
  - 同一轮不要跨子域混写
  - 开工前先核对下文 `Gate Alignment` 与 `Shared Write-Set Serialization`；不满足启动条件时，必须停回 review

## 当前状态快照

> 本节记录 `2026-04-06` 基于仓库静态核对得到的当前状态，用于避免把本计划的目标态误读成“已修复现状”。状态标签仅表示当前落地程度，不改变 gate、审批或执行顺序要求。

| Task | 当前状态 | 当前结论 |
| --- | --- | --- |
| `Task 1` | `部分存在` | 已有 discover helper 单测，但未补 `stage trace / cursor snapshot / rollback` integration 行为锁。 |
| `Task 2` | `部分存在` | detail stage flow 已拆到独立文件，但 `run_job.py` 仍持有 runtime / cursor owner，新增 owner 文件未创建。 |
| `Task 3` | `存在` | 分享入口 workflow contract 测试未补，`router.py` / `callbacks.py` / `resolve_no_tmdb.py` 仍共持主流程。 |
| `Task 4` | `存在` | `share_submit_workflow.py`、`share_subscription_gateway.py`、`share_entry_context.py` 均未创建。 |
| `Task 5` | `部分存在` | 已有部分 cloak unit tests，但 integration flow test 未落，失败语义锁仍不完整。 |
| `Task 6` | `存在` | `cloak_backend.py` 仍同时承担 challenge / session / navigation 细节，3 个 owner 文件未创建。 |
| `Task 7` | `存在` | `handlers_cloud115.py` 与 `dispatcher.py` 仍双轨持有 offline submit 流程，contract / integration test 未建。 |
| `Task 8` | `部分存在` | `dispatch_*` 已拆分，但 `dispatcher.py` 仍保留下载、审计和 runner 细节，入口 contract test 未建。 |
| `Task 9` | `存在` | HTTP / DB handler 仍各自维护 runtime template，共享模板与 parity / policy 测试未创建。 |
| `Task 10` | `存在` | TG crawler workflow contract 测试缺失，现有测试仍以 package / delegate 取向为主。 |
| `Task 11` | `存在` | MediaHelp workflow contract 测试缺失，菜单 / detail / execute 编排仍集中在 `handlers.py`。 |
| `Task 12` | `部分存在` | 已有 hint budget / short-circuit 机制，但缺专用 detail budget 与 contract 测试。 |
| `Task 13` | `部分存在` | payload builder / parser 已部分落地，但调用方仍广泛传递 `dict[str, Any]`，contract test 未建。 |
| `Task 14` | `基本已缓解` | `partial / degraded_components` 主体已存在，仍缺 `stats / chart` 两组测试矩阵。 |
| `Task 15` | `存在` | `HDHive` 仍是单文件长循环编排，planner / lock / executor 文件与 workflow test 未建。 |
| `Task 16` | `部分存在` | `logging_setup.py` 已有 fail-open warn，但 diagnostics owner 与专用 fallback test 未建。 |

## Execution Bands

1. 第一执行带：`Task 1 ~ Task 6`
2. 第二执行带：`Task 7 ~ Task 16`

说明：`执行带` 只表示文档组织顺序，不等于“当前默认可立即开工”；实际开工资格以 `Gate Alignment`、显式例外批准和共享写集串行关系为准。

## Gate Alignment

| Tasks | 范围 | gate / 例外 | 启动条件 |
| --- | --- | --- | --- |
| `Task 1 ~ Task 2` | `Crawler Pipeline` | `Gate A` | 当前波次默认可执行；必须先补行为锁，再收口 owner。 |
| `Task 10` | `TG Crawler` workflow 锁 | `Gate A` | 只允许锁 crawler 交互工作流，不得扩写到 parser / dispatcher 主入口。 |
| `Task 5 ~ Task 6`、`Task 9`、`Task 15 ~ Task 16` | `Cloak Backend` 与隔离 infra 子域 | `Gate A exception` | 仅当 `owner code write set` 保持在各自隔离子域内，且不触碰 `parser / forward_bridge / dedup` 热点文件时允许开工；`ancillary write set` 仅允许测试文件、审批记录文件与必要文档锚点，一旦 `owner code write set` 扩张，必须停回 review。 |
| `Task 3 ~ Task 4`、`Task 7 ~ Task 8`、`Task 11 ~ Task 13` | TG 入口 / dispatcher / share resolver / mediahelp | `Gate B` | 不得早于 `Parser` gate 解锁；若需提前执行，必须有显式 follow-up exception。 |
| `Task 14` | dashboard degraded-path | `Gate C opportunistic only` | 只允许在 `Forward Bridge` 阶段已解锁、且相关工作已触碰 dashboard 路径时顺带补齐；不得 standalone kickoff。 |
| dedup 主治理 | 无 | `Gate D` | 本 plan 不包含任何 `Dedup Factory` 主治理 task；若写集扩展到 dedup 主体，必须回到 `0405` 主线 review。 |

## Exception Record Requirement

- 所有 `Gate A exception`、在当前 `0405` 真相源未明示解锁前的 `early Gate B execution`、`Task 14 standalone` 以及 conflict resolution，都必须先落一条仓库内可追溯记录，不能靠口头同意。
- 记录位置：
  - `docs/GOVERNANCE_LEDGER.md` 的 `## 0406 Follow-up Exceptions（模板）` 区段
  - 对应 task 下必须补一行 `Approval record:`，回填 ledger 条目标题；若审批依据来自 review 结论、PR 或 commit，则统一写进该 ledger 条目的 `evidence link`
- 最小字段：
  - `task id / task name`
  - `approval type`
  - `approved by`
  - `approval date`
  - `owner code write set`
  - `ancillary write set`
  - `stop condition / rollback trigger`
  - `evidence link`
- 没有记录时，执行者必须视为“未获批”，不得启动对应 task。
- 对 `Gate A exception`，测试文件、`docs/GOVERNANCE_LEDGER.md` 记录与必要文档锚点属于允许的 `ancillary write set`；它们可以越出 owner 子域，但不得承载新业务逻辑。

## Shared Write-Set Serialization

- `Task 3 / 4 / 7` 共享 `tg_bot/app/router.py`；必须串行推进，不能并行切 PR。
- `Task 3 -> Task 4 -> Task 7 -> Task 8` 是 TG 入口主链的强制串行顺序：必须先锁分享入口工作流，再收口分享入口 owner，再稳定离线提交 contract，最后才能收紧 dispatcher 入口。
- `Task 7 / 8` 共享 `tg_bot/app/dispatcher.py` 与 `tg_bot/app/dispatch_*`；`Task 8` 不得早于 `Task 4` 与 `Task 7` 开工或并行切 PR。
- `Task 12 / 13` 共享 `application/usecases/share_resolver/tmdb_lookup_parts.py`；必须先锁 detail 调用预算，再做 payload builder 显式化。
- `Task 14` 是机会式 piggyback task；不得用“当前没人改 dashboard”当成提前开工理由。
- 任一 task 一旦把写集扩展到 `parser / forward_bridge / dedup factory` 主热点，当前 task 视为超界，必须停回 plan review。

## File Map

### Crawler Pipeline

- Modify: `crawler/pipeline/run_job.py`
- Modify: `crawler/pipeline/job_prepare_flow.py`
- Modify: `crawler/pipeline/job_persist_flow.py`
- Modify: `crawler/pipeline/job_finalize_flow.py`
- Create: `crawler/pipeline/job_cursor_state.py`
- Create: `crawler/pipeline/job_stage_runtime.py`
- Test: `tests/unit/crawler/test_run_job_pr3.py`
- Test: `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
- Test: `tests/integration/test_crawler_pipeline_consistency.py`

### TG 分享入口

- Modify: `tg_bot/features/share/callbacks.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/share/resolve_no_tmdb.py`
- Create: `tg_bot/features/share/share_submit_workflow.py`
- Create: `tg_bot/features/share/share_subscription_gateway.py`
- Create: `tg_bot/features/share/share_entry_context.py`
- Test: `tests/unit/test_share_callbacks_pr2.py`
- Test: `tests/unit/test_tg_share_entry_workflow.py`
- Test: `tests/integration/test_tg_share_entry_flow.py`

### Cloak Backend

- Modify: `web_access/executors/stealth_backends/cloak_backend.py`
- Modify: `web_access/executors/stealth_backends/cloak_support.py`
- Create: `web_access/executors/stealth_backends/cloak_navigation.py`
- Create: `web_access/executors/stealth_backends/cloak_challenge_state.py`
- Create: `web_access/executors/stealth_backends/cloak_session_runtime.py`
- Test: `tests/unit/web_access/test_stealth_backends.py`
- Test: `tests/unit/web_access/test_cloak_backend_pr3.py`
- Test: `tests/integration/test_web_access_cloak_backend_flow.py`

### NQ-01 Cloud115 Offline Submit

- Modify: `tg_bot/app/handlers_cloud115.py`
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/type_hub/type_hub_usecase.py`
- Test: `tests/unit/test_cloud115_offline_submit_contract.py`
- Test: `tests/integration/test_cloud115_offline_submit_flow.py`

### NQ-02 Dispatcher Entry Thinning

- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tg_bot/app/dispatch_audit.py`
- Modify: `tg_bot/app/dispatch_callback.py`
- Test: `tests/unit/test_app_dispatcher_entry_contract.py`

### NQ-03 Exception Runtime Template

- Modify: `core/http/exception_handler.py`
- Modify: `core/exceptions/db_handler.py`
- Create: `core/exceptions/runtime_template.py`
- Test: `tests/unit/test_exception_runtime_template_parity.py`
- Test: `tests/contract/test_exception_runtime_policy_contract.py`

### NQ-04 TG Crawler Handlers Workflow

- Modify: `tg_bot/features/crawler/handlers.py`
- Test: `tests/unit/test_tg_crawler_handlers_workflow.py`
- Test: `tests/integration/test_tg_crawler_panel_flow.py`

### NQ-05 MediaHelp Handlers Workflow

- Modify: `tg_bot/features/mediahelp/handlers.py`
- Test: `tests/unit/test_mediahelp_handlers_workflow.py`
- Test: `tests/integration/test_mediahelp_menu_flow.py`

### NQ-06 TMDB Detail Budget

- Modify: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- Test: `tests/unit/test_tmdb_lookup_detail_budget.py`
- Test: `tests/contract/test_tmdb_lookup_short_circuit_contract.py`

### NQ-07 TMDB Payload Contract

- Modify: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- Modify: `application/usecases/share_resolver/flow_candidate_helpers.py`
- Modify: `application/usecases/share_resolver/tmdb_candidate_flow.py`
- Modify: `application/usecases/share_resolver/flow_types.py`
- Test: `tests/unit/test_share_resolver_tmdb_payload_contract.py`

### NQ-08 Dashboard Degraded-Path

- Modify: `services/dashboard/usecases.py`
- Modify: `tests/unit/test_dashboard_services_usecase.py`
- Test: `tests/unit/test_dashboard_stats_usecase.py`
- Test: `tests/unit/test_dashboard_chart_usecase.py`

### NQ-09 HDHive Checkin Workflow

- Modify: `core/services/hdhive_checkin.py`
- Create: `core/services/hdhive_checkin_planner.py`
- Create: `core/services/hdhive_checkin_lock.py`
- Create: `core/services/hdhive_checkin_executor.py`
- Test: `tests/unit/test_hdhive_checkin_workflow.py`

### NQ-10 Logging Fail-Open Diagnostics

- Modify: `core/logging/logging_setup.py`
- Test: `tests/unit/test_logging_setup_fallbacks.py`

### Task 1: 冻结 Crawler Pipeline 行为契约

**当前状态（2026-04-06 仓库静态核对）：** `部分存在`。`tests/unit/crawler/test_run_job_pr3.py` 与 `tests/unit/crawler/test_run_job_stage_flow_pr11.py` 已存在，但 `stage trace / cursor snapshot / rollback reason` 行为锁与 `tests/integration/test_crawler_pipeline_consistency.py` 仍未落地。

**Files:**
- Modify: `crawler/pipeline/run_job.py`
- Modify: `tests/unit/crawler/test_run_job_pr3.py`
- Modify: `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
- Create: `tests/integration/test_crawler_pipeline_consistency.py`
- Test: `tests/unit/crawler/test_run_job_pr3.py`
- Test: `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
- Test: `tests/integration/test_crawler_pipeline_consistency.py`

- [ ] **Step 1: 写失败测试**

```python
def test_pipeline_stage_order_is_stable() -> None:
    trace = run_job_with_trace(...)
    assert trace.stage_names == ["prepare", "persist", "finalize"]


def test_pipeline_rollback_preserves_cursor_reason() -> None:
    result = run_job_with_failure(...)
    assert result.error_code == "persist_failed"
    assert result.cursor_snapshot["stage"] == "persist"
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py`
Expected: FAIL，失败点集中在阶段 trace、cursor snapshot 或 rollback 语义缺少稳定 seam。

- [ ] **Step 3: 写最小实现**

```python
@dataclass(slots=True)
class JobStageTrace:
    stage_names: list[str]
    cursor_snapshot: dict[str, object]
```

- [ ] **Step 4: 复跑行为锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add crawler/pipeline/run_job.py tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py
git commit -m "test(crawler): 锁定 pipeline 行为契约"
```

### Task 2: 收薄 Crawler Pipeline 入口

**当前状态（2026-04-06 仓库静态核对）：** `部分存在`。detail flow 已拆到 `job_prepare_flow.py`、`job_persist_flow.py`、`job_finalize_flow.py`，但 `crawler/pipeline/run_job.py` 仍集中持有 runtime / cursor / result owner，`job_cursor_state.py` 与 `job_stage_runtime.py` 尚未创建。

**Files:**
- Modify: `crawler/pipeline/run_job.py`
- Modify: `crawler/pipeline/job_prepare_flow.py`
- Modify: `crawler/pipeline/job_persist_flow.py`
- Modify: `crawler/pipeline/job_finalize_flow.py`
- Create: `crawler/pipeline/job_cursor_state.py`
- Create: `crawler/pipeline/job_stage_runtime.py`
- Test: `tests/unit/crawler/test_run_job_pr3.py`
- Test: `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
- Test: `tests/integration/test_crawler_pipeline_consistency.py`

**Start condition:** 必须在 `Task 1` 行为锁稳定、并已创建 `tests/integration/test_crawler_pipeline_consistency.py` 后执行。

- [ ] **Step 1: 写失败测试**

```python
def test_run_job_only_orchestrates_stages() -> None:
    result = run_job(...)
    assert result.trace_owner == "JobStageRuntime"
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py`
Expected: FAIL，失败点集中在 `run_job.py` 仍然持有状态 owner 与阶段细节。

- [ ] **Step 3: 写最小实现**

```python
@dataclass(slots=True)
class JobCursorState:
    current_stage: str
    last_persisted_offset: int | None


@dataclass(slots=True)
class JobStageRuntime:
    trace_id: str
    started_at: float
```

- [ ] **Step 4: 复跑行为锁与邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py tests/unit/test_crawler_runs_endpoints_pr2.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add crawler/pipeline/run_job.py crawler/pipeline/job_prepare_flow.py crawler/pipeline/job_persist_flow.py crawler/pipeline/job_finalize_flow.py crawler/pipeline/job_cursor_state.py crawler/pipeline/job_stage_runtime.py
git commit -m "refactor(crawler): 收薄 pipeline 入口"
```

### Task 3: 冻结 TG 分享入口工作流

**当前状态（2026-04-06 仓库静态核对）：** `存在`。`tests/unit/test_share_callbacks_pr2.py` 已存在，但专用 workflow / integration 行为锁文件未创建，分享入口 route 与 fallback 语义仍分散在 `router.py`、`callbacks.py`、`resolve_no_tmdb.py`。

**Files:**
- Modify: `tg_bot/features/share/callbacks.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/share/resolve_no_tmdb.py`
- Modify: `tests/unit/test_share_callbacks_pr2.py`
- Create: `tests/unit/test_tg_share_entry_workflow.py`
- Create: `tests/integration/test_tg_share_entry_flow.py`
- Test: `tests/unit/test_share_callbacks_pr2.py`
- Test: `tests/unit/test_tg_share_entry_workflow.py`
- Test: `tests/integration/test_tg_share_entry_flow.py`

**Start condition:** `Gate B`；不得早于 `Parser` gate 解锁。若需提前执行，必须有显式 follow-up exception。
**Approval record:** 仅在当前 `0405` 真相源未明示 `Gate B` 已对本波次开放时必填。记录位置固定为 `docs/GOVERNANCE_LEDGER.md` 的 `## 0406 Follow-up Exceptions（模板）` 区段，并在此处回填对应条目标题。

- [ ] **Step 1: 写失败测试**

```python
def test_share_entry_routes_submit_flow() -> None:
    result = route_share_update(...)
    assert result.owner == "share_submit_workflow"


def test_share_entry_preserves_no_tmdb_fallback() -> None:
    result = submit_without_tmdb(...)
    assert result.reply_code == "share_no_tmdb_fallback"
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py`
Expected: FAIL，失败点集中在 route selection、callback 回流或 fallback 语义缺少稳定 owner。

- [ ] **Step 3: 写最小实现**

```python
@dataclass(slots=True)
class ShareEntryTrace:
    route_name: str
    submit_owner: str
    fallback_reason: str | None
```

- [ ] **Step 4: 复跑行为锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/features/share/callbacks.py tg_bot/app/router.py tg_bot/features/share/resolve_no_tmdb.py tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py
git commit -m "test(tg_bot): 锁定分享入口工作流"
```

### Task 4: 收口 TG 分享入口 owner

**当前状态（2026-04-06 仓库静态核对）：** `存在`。`callbacks.py` 与 `resolve_no_tmdb.py` 仍共持主流程，`share_submit_workflow.py`、`share_subscription_gateway.py`、`share_entry_context.py` 均未创建。

**Files:**
- Modify: `tg_bot/features/share/callbacks.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/share/resolve_no_tmdb.py`
- Create: `tg_bot/features/share/share_submit_workflow.py`
- Create: `tg_bot/features/share/share_subscription_gateway.py`
- Create: `tg_bot/features/share/share_entry_context.py`
- Test: `tests/unit/test_share_callbacks_pr2.py`
- Test: `tests/unit/test_tg_share_entry_workflow.py`
- Test: `tests/integration/test_tg_share_entry_flow.py`

**Start condition:** `Gate B`，且应在 `Task 3` 行为锁稳定后执行；与 `Task 7` 共享 `tg_bot/app/router.py`，不得并行切 PR。
**Approval record:** 仅在当前 `0405` 真相源未明示 `Gate B` 已对本波次开放时必填。记录位置固定为 `docs/GOVERNANCE_LEDGER.md` 的 `## 0406 Follow-up Exceptions（模板）` 区段，并在此处回填对应条目标题。

- [ ] **Step 1: 写失败测试**

```python
def test_share_entry_owner_is_not_callbacks_module() -> None:
    result = run_share_submit(...)
    assert result.owner == "ShareSubmitWorkflow"
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py`
Expected: FAIL，失败点集中在 `callbacks.py`、`router.py`、`resolve_no_tmdb.py` 仍共持主流程。

- [ ] **Step 3: 写最小实现**

```python
class ShareSubmitWorkflow:
    async def handle_submit(self, ctx: ShareEntryContext) -> ShareWorkflowResult: ...


class ShareSubscriptionGateway:
    async def sync_subscription(self, ctx: ShareEntryContext) -> SubscriptionResult: ...
```

- [ ] **Step 4: 复跑行为锁与邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py tests/unit/test_tg_link_routing_policy_v8.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/features/share/callbacks.py tg_bot/app/router.py tg_bot/features/share/resolve_no_tmdb.py tg_bot/features/share/share_submit_workflow.py tg_bot/features/share/share_subscription_gateway.py tg_bot/features/share/share_entry_context.py
git commit -m "refactor(tg_bot): 收口分享入口 owner"
```

### Task 5: 冻结 Cloak Backend 失败语义

**当前状态（2026-04-06 仓库静态核对）：** `部分存在`。`tests/unit/web_access/test_stealth_backends.py` 与 `tests/unit/web_access/test_cloak_backend_pr3.py` 已覆盖部分失败语义，但 `tests/integration/test_web_access_cloak_backend_flow.py` 未创建，错误分类与 degraded fallback 仍未被完整冻结。

**Files:**
- Modify: `web_access/executors/stealth_backends/cloak_backend.py`
- Modify: `tests/unit/web_access/test_stealth_backends.py`
- Modify: `tests/unit/web_access/test_cloak_backend_pr3.py`
- Create: `tests/integration/test_web_access_cloak_backend_flow.py`
- Test: `tests/unit/web_access/test_stealth_backends.py`
- Test: `tests/unit/web_access/test_cloak_backend_pr3.py`
- Test: `tests/integration/test_web_access_cloak_backend_flow.py`

**Start condition:** `Gate A exception`；仅当 `owner code write set` 保持在 `web_access/executors/stealth_backends/*` 子域内时允许开工；测试文件、审批记录与必要文档锚点可作为 `ancillary write set` 越出子域，但不得承载新业务逻辑。
**Approval record:** `task-5-cloak-backend-failure-semantics`

- [ ] **Step 1: 写失败测试**

```python
def test_cloak_backend_distinguishes_challenge_blocked() -> None:
    result = run_cloak_backend(...)
    assert result.error_code == "challenge_blocked"


def test_cloak_backend_distinguishes_navigation_failed() -> None:
    result = run_cloak_backend(...)
    assert result.error_code == "navigation_failed"
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_stealth_backends.py tests/unit/web_access/test_cloak_backend_pr3.py tests/integration/test_web_access_cloak_backend_flow.py`
Expected: FAIL，失败点集中在错误分类、degraded fallback 或 content-empty 语义不稳定。

- [ ] **Step 3: 写最小实现**

```python
@dataclass(slots=True)
class CloakExecutionTrace:
    challenge_state: str
    session_state: str
    navigation_state: str
```

- [ ] **Step 4: 复跑行为锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_stealth_backends.py tests/unit/web_access/test_cloak_backend_pr3.py tests/integration/test_web_access_cloak_backend_flow.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add web_access/executors/stealth_backends/cloak_backend.py tests/unit/web_access/test_stealth_backends.py tests/unit/web_access/test_cloak_backend_pr3.py tests/integration/test_web_access_cloak_backend_flow.py
git commit -m "test(web_access): 锁定 cloak backend 失败语义"
```

### Task 6: 收薄 Cloak Backend 入口

**当前状态（2026-04-06 仓库静态核对）：** `存在`。`web_access/executors/stealth_backends/cloak_backend.py` 仍同时承担 challenge、session、navigation 与 context state capture，`cloak_navigation.py`、`cloak_challenge_state.py`、`cloak_session_runtime.py` 均未创建。

**Files:**
- Modify: `web_access/executors/stealth_backends/cloak_backend.py`
- Modify: `web_access/executors/stealth_backends/cloak_support.py`
- Create: `web_access/executors/stealth_backends/cloak_navigation.py`
- Create: `web_access/executors/stealth_backends/cloak_challenge_state.py`
- Create: `web_access/executors/stealth_backends/cloak_session_runtime.py`
- Test: `tests/unit/web_access/test_stealth_backends.py`
- Test: `tests/unit/web_access/test_cloak_backend_pr3.py`
- Test: `tests/integration/test_web_access_cloak_backend_flow.py`

**Start condition:** `Gate A exception`，且应在 `Task 5` 失败语义锁稳定后执行；`owner code write set` 必须留在 `web_access/executors/stealth_backends/*`，测试文件、审批记录与必要文档锚点按 `ancillary write set` 处理。
**Approval record:** `task-6-cloak-backend-entry-thinning`

- [ ] **Step 1: 写失败测试**

```python
def test_cloak_backend_only_maps_boundary_errors() -> None:
    result = run_cloak_backend(...)
    assert result.owner == "CloakNavigation"
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_stealth_backends.py tests/unit/web_access/test_cloak_backend_pr3.py tests/integration/test_web_access_cloak_backend_flow.py`
Expected: FAIL，失败点集中在 `cloak_backend.py` 仍同时承担 challenge、session 和 navigation 细节。

- [ ] **Step 3: 写最小实现**

```python
class CloakChallengeState:
    def classify(self, page_state: dict[str, object]) -> str: ...


class CloakSessionRuntime:
    async def open(self) -> BrowserSession: ...
```

- [ ] **Step 4: 复跑行为锁与邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_stealth_backends.py tests/unit/web_access/test_cloak_backend_pr3.py tests/integration/test_web_access_cloak_backend_flow.py tests/unit/crawler/test_runtime_web_access_only.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add web_access/executors/stealth_backends/cloak_backend.py web_access/executors/stealth_backends/cloak_support.py web_access/executors/stealth_backends/cloak_navigation.py web_access/executors/stealth_backends/cloak_challenge_state.py web_access/executors/stealth_backends/cloak_session_runtime.py
git commit -m "refactor(web_access): 收薄 cloak backend 入口"
```

### Task 7: NQ-01 Cloud115 离线提交收口

**当前状态（2026-04-06 仓库静态核对）：** `存在`。`tg_bot/app/handlers_cloud115.py` 与 `tg_bot/app/dispatcher.py` 仍双轨持有 offline submit 流程，`job_id / error_code` contract 与 integration test 未落地。

**Files:**
- Modify: `tg_bot/app/handlers_cloud115.py`
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/type_hub/type_hub_usecase.py`
- Create: `tests/unit/test_cloud115_offline_submit_contract.py`
- Create: `tests/integration/test_cloud115_offline_submit_flow.py`
- Test: `tests/unit/test_cloud115_offline_submit_contract.py`
- Test: `tests/integration/test_cloud115_offline_submit_flow.py`

**Start condition:** `Gate B`；与 `Task 3 / 4` 共享 `tg_bot/app/router.py`，必须串行推进。
**Approval record:** 仅在当前 `0405` 真相源未明示 `Gate B` 已对本波次开放时必填。记录位置固定为 `docs/GOVERNANCE_LEDGER.md` 的 `## 0406 Follow-up Exceptions（模板）` 区段，并在此处回填对应条目标题。

- [ ] **Step 1: 写失败测试**

```python
def test_offline_submit_preserves_job_id_and_error_shape() -> None:
    result = run_offline_submit(...)
    assert result["job_id"] == "job-1"
    assert result["error_code"] in {"timeout", "internal_error", "empty_receipt"}
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py tests/unit/test_cloud115_offline_submit_flow_poll_direct_submodules_pr162.py`
Expected: FAIL，失败点集中在双轨实现的回执 shape、超时语义或 `job_id` 透传不一致。

- [ ] **Step 3: 写最小实现**

```python
async def run_cloud115_offline_submit(...):
    return await type_hub_usecase.submit_cloud115(...)
```

- [ ] **Step 4: 复跑 contract 与邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py tests/unit/test_cloud115_offline_submit_usecase_direct_dedup_flow_pr163.py tests/unit/test_cloud115_offline_submit_helpers_delegate_pr52.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/app/handlers_cloud115.py tg_bot/app/dispatcher.py tg_bot/app/router.py tg_bot/features/type_hub/type_hub_usecase.py tests/unit/test_cloud115_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py
git commit -m "refactor(cloud115): 收口离线提交单入口"
```

### Task 8: NQ-02 Dispatcher 入口瘦身

**当前状态（2026-04-06 仓库静态核对）：** `部分存在`。`dispatch_message.py`、`dispatch_audit.py`、`dispatch_callback.py` 已拆出，但 `tg_bot/app/dispatcher.py` 仍保留下载、审计、route runner 等细节，`tests/unit/test_app_dispatcher_entry_contract.py` 未创建。

**Files:**
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tg_bot/app/dispatch_audit.py`
- Modify: `tg_bot/app/dispatch_callback.py`
- Create: `tests/unit/test_app_dispatcher_entry_contract.py`
- Test: `tests/unit/test_app_dispatcher_entry_contract.py`

**Start condition:** `Gate B`，且必须在 `Task 7` 稳定离线提交 contract 后执行；与 `Task 7` 共享 `tg_bot/app/dispatcher.py` / `dispatch_*` 写集。
**Approval record:** 仅在当前 `0405` 真相源未明示 `Gate B` 已对本波次开放时必填。记录位置固定为 `docs/GOVERNANCE_LEDGER.md` 的 `## 0406 Follow-up Exceptions（模板）` 区段，并在此处回填对应条目标题。

- [ ] **Step 1: 写失败测试**

```python
def test_dispatcher_only_keeps_process_update_and_delegation() -> None:
    exports = inspect_dispatcher_symbols()
    assert exports == {"process_update", "build_update_context", "route_update"}
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_app_dispatcher_live_modules_pr103.py`
Expected: FAIL，失败点集中在 `dispatcher.py` 仍包含下载、审计或 callback helper。

- [ ] **Step 3: 写最小实现**

```python
async def process_update(update, context):
    return await dispatch_message.route_update(update, context)
```

- [ ] **Step 4: 复跑入口 contract 与分发邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_app_dispatcher_live_prefixes_pr94.py tests/unit/test_app_dispatcher_live_common_helpers_pr127.py tests/unit/test_tg_dispatcher_pr2.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/app/dispatcher.py tg_bot/app/dispatch_message.py tg_bot/app/dispatch_audit.py tg_bot/app/dispatch_callback.py tests/unit/test_app_dispatcher_entry_contract.py
git commit -m "refactor(dispatcher): 收紧入口并清退影子 helper"
```

### Task 9: NQ-03 HTTP / DB 异常 runtime template 收口

**当前状态（2026-04-06 仓库静态核对）：** `存在`。`core/http/exception_handler.py` 与 `core/exceptions/db_handler.py` 仍各自维护 retry / safe_context 模板，`core/exceptions/runtime_template.py` 与 parity / policy 测试均未创建。

**Files:**
- Modify: `core/http/exception_handler.py`
- Modify: `core/exceptions/db_handler.py`
- Create: `core/exceptions/runtime_template.py`
- Create: `tests/unit/test_exception_runtime_template_parity.py`
- Create: `tests/contract/test_exception_runtime_policy_contract.py`
- Test: `tests/unit/test_exception_runtime_template_parity.py`
- Test: `tests/contract/test_exception_runtime_policy_contract.py`

**Start condition:** `Gate A exception`；`owner code write set` 不得扩展出异常 runtime 模板子域，测试文件、审批记录与必要文档锚点按 `ancillary write set` 处理。
**Approval record:** `task-9-exception-runtime-template`

- [ ] **Step 1: 写失败测试**

```python
def test_sync_async_runtime_template_share_same_error_policy() -> None:
    assert build_sync_result(...) == build_async_result(...)
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_exception_runtime_template_parity.py tests/contract/test_exception_runtime_policy_contract.py tests/contract/test_http_exception_handler_properties.py tests/contract/test_db_exception_handler_properties.py`
Expected: FAIL，失败点集中在 sync / async 或 HTTP / DB 两侧策略不一致。

- [ ] **Step 3: 写最小实现**

```python
def run_with_runtime_template(...): ...
async def run_with_runtime_template_async(...): ...
```

- [ ] **Step 4: 复跑 parity / policy / 邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_exception_runtime_template_parity.py tests/contract/test_exception_runtime_policy_contract.py tests/contract/test_exception_mapping_properties.py tests/contract/test_exception_metrics.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add core/http/exception_handler.py core/exceptions/db_handler.py core/exceptions/runtime_template.py tests/unit/test_exception_runtime_template_parity.py tests/contract/test_exception_runtime_policy_contract.py
git commit -m "refactor(exceptions): 收口共享运行时模板"
```

### Task 10: NQ-04 TG Crawler 交互工作流测试锁

**当前状态（2026-04-06 仓库静态核对）：** `存在`。`tg_bot/features/crawler/handlers.py` 仍直接承载 `panel -> search -> deliver -> run -> callback` 主链，计划中的 workflow / integration test 文件尚未创建。

**Files:**
- Modify: `tg_bot/features/crawler/handlers.py`
- Create: `tests/unit/test_tg_crawler_handlers_workflow.py`
- Create: `tests/integration/test_tg_crawler_panel_flow.py`
- Test: `tests/unit/test_tg_crawler_handlers_workflow.py`
- Test: `tests/integration/test_tg_crawler_panel_flow.py`

- [ ] **Step 1: 写失败测试**

```python
def test_crawler_panel_workflow_covers_search_deliver_run() -> None:
    result = run_crawler_panel_flow(...)
    assert result.steps == ["panel", "search", "deliver", "run", "callback"]
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_crawler_handlers_workflow.py tests/integration/test_tg_crawler_panel_flow.py`
Expected: FAIL，失败点集中在真实 workflow contract 仍缺失。

- [ ] **Step 3: 写最小实现**

```python
def build_crawler_panel_trace(...) -> dict[str, object]:
    return {"route": "crawler_panel"}
```

- [ ] **Step 4: 复跑 workflow 与 crawler 邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_crawler_handlers_workflow.py tests/integration/test_tg_crawler_panel_flow.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_service_stage_flow_pr11.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/features/crawler/handlers.py tests/unit/test_tg_crawler_handlers_workflow.py tests/integration/test_tg_crawler_panel_flow.py
git commit -m "test(crawler): 锁定 tg crawler 交互工作流"
```

### Task 11: NQ-05 MediaHelp 交互编排测试锁

**当前状态（2026-04-06 仓库静态核对）：** `存在`。`tg_bot/features/mediahelp/handlers.py` 仍集中承载菜单、detail、目录选择与执行编排，专用 workflow / integration test 文件尚未创建。

**Files:**
- Modify: `tg_bot/features/mediahelp/handlers.py`
- Create: `tests/unit/test_mediahelp_handlers_workflow.py`
- Create: `tests/integration/test_mediahelp_menu_flow.py`
- Test: `tests/unit/test_mediahelp_handlers_workflow.py`
- Test: `tests/integration/test_mediahelp_menu_flow.py`

**Start condition:** 默认按 `Gate B` 执行；若写集严格限制在 `tg_bot/features/mediahelp/handlers.py + tests`，可走显式例外审批。
**Approval record:** 若按显式例外提前执行，或当前 `0405` 真相源未明示 `Gate B` 已对本波次开放，则必填。记录位置固定为 `docs/GOVERNANCE_LEDGER.md` 的 `## 0406 Follow-up Exceptions（模板）` 区段，并在此处回填对应条目标题。

- [ ] **Step 1: 写失败测试**

```python
def test_mediahelp_menu_workflow_covers_detail_select_and_execute() -> None:
    result = run_mediahelp_flow(...)
    assert result.steps == ["menu", "detail", "select_dir", "execute"]
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_mediahelp_handlers_workflow.py tests/integration/test_mediahelp_menu_flow.py`
Expected: FAIL，失败点集中在菜单 callback、目录选择或 115 交叉操作没有真实 workflow 锁。

- [ ] **Step 3: 写最小实现**

```python
def build_mediahelp_trace(...) -> dict[str, object]:
    return {"route": "mediahelp_menu"}
```

- [ ] **Step 4: 复跑 workflow 与 mediahelp 邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_mediahelp_handlers_workflow.py tests/integration/test_mediahelp_menu_flow.py tests/unit/test_mediahelp_handlers_live_helpers_pr95.py tests/unit/test_mediahelp_handlers_direct_cloud115_persistence_pr217.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/features/mediahelp/handlers.py tests/unit/test_mediahelp_handlers_workflow.py tests/integration/test_mediahelp_menu_flow.py
git commit -m "test(mediahelp): 锁定菜单与执行工作流"
```

### Task 12: NQ-06 TMDB Detail 调用预算收缩

**当前状态（2026-04-06 仓库静态核对）：** `部分存在`。仓库已有 `compute_adaptive_hint_budget` 与部分 short-circuit 测试，但 `tests/unit/test_tmdb_lookup_detail_budget.py`、`tests/contract/test_tmdb_lookup_short_circuit_contract.py` 尚未创建，detail 调用预算仍未被单独锁定。

**Files:**
- Modify: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- Create: `tests/unit/test_tmdb_lookup_detail_budget.py`
- Create: `tests/contract/test_tmdb_lookup_short_circuit_contract.py`
- Test: `tests/unit/test_tmdb_lookup_detail_budget.py`
- Test: `tests/contract/test_tmdb_lookup_short_circuit_contract.py`

**Start condition:** `Gate B`；必须先稳定 detail budget，再进入 `Task 13` 的 payload builder 显式化。
**Approval record:** 仅在当前 `0405` 真相源未明示 `Gate B` 已对本波次开放时必填。记录位置固定为 `docs/GOVERNANCE_LEDGER.md` 的 `## 0406 Follow-up Exceptions（模板）` 区段，并在此处回填对应条目标题。

- [ ] **Step 1: 写失败测试**

```python
def test_tmdb_detail_is_not_called_when_stage_a_is_locked() -> None:
    assert lookup_with_locked_seed(...).detail_calls == 0
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_lookup_detail_budget.py tests/contract/test_tmdb_lookup_short_circuit_contract.py`
Expected: FAIL，失败点集中在热路径仍会提前打 detail。

- [ ] **Step 3: 写最小实现**

```python
if locked_payload or seed_hit_without_merge:
    return locked_payload
```

- [ ] **Step 4: 复跑预算 contract 与 TMDB 邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_lookup_detail_budget.py tests/contract/test_tmdb_lookup_short_circuit_contract.py tests/unit/test_tmdb_autopick_year_guard.py tests/unit/test_share_resolver_e2e_external_id_lock.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add application/usecases/share_resolver/tmdb_lookup_parts.py tests/unit/test_tmdb_lookup_detail_budget.py tests/contract/test_tmdb_lookup_short_circuit_contract.py
git commit -m "perf(share-resolver): 收缩 tmdb detail 调用预算"
```

### Task 13: NQ-07 TMDB Payload 契约显式化

**当前状态（2026-04-06 仓库静态核对）：** `部分存在`。`application/usecases/share_resolver/flow_types.py` 已有 payload builder / parser，但 `flow_candidate_helpers.py` 等调用方仍广泛传递原始 `dict[str, Any]`，`tests/unit/test_share_resolver_tmdb_payload_contract.py` 未创建。

**Files:**
- Modify: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- Modify: `application/usecases/share_resolver/flow_candidate_helpers.py`
- Modify: `application/usecases/share_resolver/tmdb_candidate_flow.py`
- Modify: `application/usecases/share_resolver/flow_types.py`
- Create: `tests/unit/test_share_resolver_tmdb_payload_contract.py`
- Test: `tests/unit/test_share_resolver_tmdb_payload_contract.py`

**Start condition:** `Gate B`，且必须在 `Task 12` 稳定后串行执行；与 `Task 12` 共享 `tmdb_lookup_parts.py` 写集。
**Approval record:** 仅在当前 `0405` 真相源未明示 `Gate B` 已对本波次开放时必填。记录位置固定为 `docs/GOVERNANCE_LEDGER.md` 的 `## 0406 Follow-up Exceptions（模板）` 区段，并在此处回填对应条目标题。

- [ ] **Step 1: 写失败测试**

```python
def test_tmdb_payload_builder_exposes_stable_shape() -> None:
    payload = build_candidate_payload(...)
    assert {"kind", "id", "title", "year"} <= set(payload)
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_tmdb_payload_contract.py`
Expected: FAIL，失败点集中在调用方仍有手拼 dict 的漂移点。

- [ ] **Step 3: 写最小实现**

```python
class TmdbPayloadBuilder:
    @staticmethod
    def build_candidate(...): ...
```

- [ ] **Step 4: 复跑 payload contract 与 share resolver 邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_tmdb_payload_contract.py tests/unit/test_share_resolver_flow_types.py tests/unit/test_share_resolver_usecase_direct_decision_rules_pr285.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add application/usecases/share_resolver/tmdb_lookup_parts.py application/usecases/share_resolver/flow_candidate_helpers.py application/usecases/share_resolver/tmdb_candidate_flow.py application/usecases/share_resolver/flow_types.py tests/unit/test_share_resolver_tmdb_payload_contract.py
git commit -m "refactor(share-resolver): 显式化 tmdb payload builder"
```

### Task 14: NQ-08 Dashboard degraded-path 测试矩阵

**当前状态（2026-04-06 仓库静态核对）：** `基本已缓解`。`services/dashboard/usecases.py` 已返回 `partial / degraded_components`，`tests/unit/test_dashboard_services_usecase.py` 也已有部分覆盖；但 `tests/unit/test_dashboard_stats_usecase.py` 与 `tests/unit/test_dashboard_chart_usecase.py` 仍未创建，矩阵尚未补齐。

**Files:**
- Modify: `services/dashboard/usecases.py`
- Modify: `tests/unit/test_dashboard_services_usecase.py`
- Create: `tests/unit/test_dashboard_stats_usecase.py`
- Create: `tests/unit/test_dashboard_chart_usecase.py`
- Test: `tests/unit/test_dashboard_stats_usecase.py`
- Test: `tests/unit/test_dashboard_chart_usecase.py`

**Start condition:** `Gate C opportunistic only`；只有当同一已批准执行批次或同一 PR 中已有非 `Task 14` 工作先触碰 `services/dashboard/usecases.py` 或 `tests/unit/test_dashboard_services_usecase.py` 时才可 piggyback；否则必须先补一条 `standalone Task 14 exception` 批准记录。
**Approval record:** 若 standalone 启动则必填。记录位置固定为 `docs/GOVERNANCE_LEDGER.md` 的 `## 0406 Follow-up Exceptions（模板）` 区段，并在此处回填对应条目标题。

- [ ] **Step 1: 写失败测试**

```python
def test_dashboard_chart_keeps_partial_when_fallback_runs() -> None:
    result = get_chart(...)
    assert result["partial"] is True
    assert "emby_chart" in result["degraded_components"]
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dashboard_stats_usecase.py tests/unit/test_dashboard_chart_usecase.py tests/unit/test_dashboard_services_usecase.py`
Expected: FAIL，失败点集中在 `partial` 与 `degraded_components` 还没被稳定锁住。

- [ ] **Step 3: 写最小实现**

```python
def _record_degraded(target: set[str], component: str) -> None:
    target.add(component)
```

- [ ] **Step 4: 复跑 dashboard 契约与页面层烟雾**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dashboard_stats_usecase.py tests/unit/test_dashboard_chart_usecase.py tests/unit/test_dashboard_services_usecase.py tests/unit/test_dashboard_view_models_pr3.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/dashboard/usecases.py tests/unit/test_dashboard_services_usecase.py tests/unit/test_dashboard_stats_usecase.py tests/unit/test_dashboard_chart_usecase.py
git commit -m "test(dashboard): 锁定 degraded-path 契约"
```

### Task 15: NQ-09 HDHive 自动签到编排拆分

**当前状态（2026-04-06 仓库静态核对）：** `存在`。`core/services/hdhive_checkin.py` 仍是单文件长循环编排，`hdhive_checkin_planner.py`、`hdhive_checkin_lock.py`、`hdhive_checkin_executor.py` 与 workflow test 尚未创建。

**Files:**
- Modify: `core/services/hdhive_checkin.py`
- Create: `core/services/hdhive_checkin_planner.py`
- Create: `core/services/hdhive_checkin_lock.py`
- Create: `core/services/hdhive_checkin_executor.py`
- Create: `tests/unit/test_hdhive_checkin_workflow.py`
- Test: `tests/unit/test_hdhive_checkin_workflow.py`

**Start condition:** `Gate A exception`；`owner code write set` 仅限 `HDHive` 子域，测试文件、审批记录与必要文档锚点按 `ancillary write set` 处理。
**Approval record:** 必填。执行前在 `docs/GOVERNANCE_LEDGER.md` 的 `## 0406 Follow-up Exceptions（模板）` 区段补一条 `Gate A exception` 记录，并在此处回填对应条目标题。

- [ ] **Step 1: 写失败测试**

```python
def test_hdhive_workflow_separates_planner_lock_and_executor() -> None:
    result = run_hdhive_checkin(...)
    assert result.owner_chain == ["planner", "lock", "executor"]
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hdhive_checkin_workflow.py`
Expected: FAIL，失败点集中在长循环服务还不便直接验证。

- [ ] **Step 3: 写最小实现**

```python
class HDHiveCheckinPlanner: ...
class HDHiveCheckinLock: ...
class HDHiveCheckinExecutor: ...
```

- [ ] **Step 4: 复跑 workflow 与 HDHive 邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hdhive_checkin_workflow.py tests/unit/test_hdhive_service_pr_e2.py tests/unit/test_hdhive_action_discovery_pr12.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add core/services/hdhive_checkin.py core/services/hdhive_checkin_planner.py core/services/hdhive_checkin_lock.py core/services/hdhive_checkin_executor.py tests/unit/test_hdhive_checkin_workflow.py
git commit -m "refactor(hdhive): 拆分签到调度与执行链"
```

### Task 16: NQ-10 Logging fail-open 自诊断补强

**当前状态（2026-04-06 仓库静态核对）：** `部分存在`。`core/logging/logging_setup.py` 已在文件 handler 创建失败时 fail-open 并发出 warning，但 diagnostics owner 与 `tests/unit/test_logging_setup_fallbacks.py` 仍未创建。

**Files:**
- Modify: `core/logging/logging_setup.py`
- Create: `tests/unit/test_logging_setup_fallbacks.py`
- Test: `tests/unit/test_logging_setup_fallbacks.py`

**Start condition:** `Gate A exception`；`owner code write set` 仅限 logging 初始化子域，不得顺手扩写 shared bootstrap，测试文件、审批记录与必要文档锚点按 `ancillary write set` 处理。
**Approval record:** 必填。执行前在 `docs/GOVERNANCE_LEDGER.md` 的 `## 0406 Follow-up Exceptions（模板）` 区段补一条 `Gate A exception` 记录，并在此处回填对应条目标题。

- [ ] **Step 1: 写失败测试**

```python
def test_logging_fallback_reports_formatter_error_once() -> None:
    result = run_logging_formatter_failure(...)
    assert result.stderr_count == 1
```

- [ ] **Step 2: 跑测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py`
Expected: FAIL，失败点集中在 silent-open 分支虽然不中断调用，但仍不可观测。

- [ ] **Step 3: 写最小实现**

```python
def report_logging_diagnostic(site_key: str, exc: Exception) -> None:
    ...
```

- [ ] **Step 4: 复跑 fallback 与 logging 邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py tests/contract/test_logging_color_properties.py tests/unit/test_core_logging_package_live_exports_pr76.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add core/logging/logging_setup.py tests/unit/test_logging_setup_fallbacks.py
git commit -m "test(logging): 锁定 fail-open 自诊断"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Review inputs:
  - `docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
  - `docs/superpowers/specs/2026-04-06-hotspot-governance-next-wave-design.md`
  - `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
  - `docs/superpowers/plans/2026-04-05-hotspot-governance-rollout.md`
  - `docs/GOVERNANCE_LEDGER.md`
- Reviewer must check:
  - 本计划是否同时保留了 `0406` 的两段代码修正内容，而不是只剩一半
  - 是否仍保持正式 implementation plan 应有的 `File Map / Task / 5-step loop / Review Loop / Execution Handoff`
  - 是否把 `NQ-01 ~ NQ-10` 合法并入同一 plan，而不是又回退成独立 roadmap / next-wave 入口
  - `Gate Alignment`、`Shared Write-Set Serialization` 与 `0405` 主线 gate 是否一致
  - 每个 `Step 2` 红测命令是否覆盖了该 task 新建的行为锁测试
  - 各 task 的 owner 边界、回归命令和提交粒度是否足够让零上下文执行者直接开工

## Execution Handoff

默认执行模式仍为 `Subagent-Driven`：

- 优先使用 `@superpowers:subagent-driven-development`，一次只执行一个 task，task 间强制复审。
- 只有人类 owner 在 implementation 开始前明确要求 inline execution 时，才切到 `@superpowers:executing-plans`，并在每个子域完成后做 checkpoint。

当前 gate 状态核验规则：

- `Gate A`: 可直接按本 plan 执行。
- `Gate B` / `Gate C`: 不在本文件里单方面宣告“已解锁”；执行前必须以 `0405` 真相源、当前仓库现状和必要的 approval record 为准。
- `Gate D`: 仍视为关闭；`Dedup Factory` 主治理不在本 plan 当前范围内。

执行建议：

- 当前默认可启动：`Task 1 ~ Task 2`、`Task 10`。
- 需要先验证 `Gate A exception` 写集约束并补齐批准记录再启动：`Task 5 ~ Task 6`、`Task 9`、`Task 15 ~ Task 16`。
- `Task 3 ~ Task 4`、`Task 7 ~ Task 8`、`Task 11 ~ Task 13` 只有在 `0405` 当前真相源已明确允许本波次进入 `Gate B`，或已补齐对应 approval record 时才能启动。
- `Task 14` 只有在 `0405` 当前真相源允许进入 `Gate C` 且满足宿主条件时才能 piggyback；否则默认仍不开工，需走 `standalone Task 14 exception`。
- 若进入 TG 入口链，严格按 `Task 3 -> Task 4 -> Task 7 -> Task 8` 串行执行；不要按执行带顺推，更不要跨子域混写。
