# R4D Dashboard SQLite Exception Policy Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 dashboard 与 sqlite adapter 子簇的 broad-exception 分档补齐，并明确当前 baseline 对 `dashboard_health.py` 与 `crawler/db/sqlite.py` 的扫描缺口。

**Architecture:** 先锁 dashboard/sqlite baseline gap 与 `R3` 前置，再分别处理 dashboard usecase / health 与 sqlite adapter。这里不能把“合理容错”全砍掉，重点是把 owner 与 degraded context 说清楚，并让 baseline 只保留有理有据的条目。`tests/unit/test_runtime_probe_contract.py` 由 `R4A` 单写，本计划若需要 probe 侧新增 coverage，只能新建 dashboard 专属 contract 文件，避免与 runtime/settings 计划并写。

**Tech Stack:** Python 3.12、pytest、dashboard usecases、sqlite adapter、baseline guardrails

---

## 2026-04-27 核查状态

- 状态：`done`
- 已落实：R4D 已完成 dashboard 聚合、dashboard health 与 crawler SQLite adapter 的 exception policy 分档；`tests/contract/test_r4_dashboard_sqlite_scope_contract.py`、`tests/unit/test_dashboard_exception_policy_r4_contract.py`、`tests/unit/test_dashboard_health_runtime_probe_r4_contract.py`、`tests/unit/test_sqlite_exception_policy_r4_contract.py` 已锁定 R3 handoff、baseline gap、dashboard 专属 probe 与 sqlite rollback/cleanup 语义。
- 未落实：无；`tests/unit/test_runtime_probe_contract.py` 在 R4D 中保持只读，没有扩边到 `services/pages/dashboard_service_loader.py` 或整个 `crawler/*`。
- 关键证据：`services/dashboard/usecases.py`、`core/services/dashboard_health.py`、`crawler/db/sqlite.py`、`tests/contract/test_r4_dashboard_sqlite_scope_contract.py`、`tests/unit/test_dashboard_exception_policy_r4_contract.py`、`tests/unit/test_dashboard_health_runtime_probe_r4_contract.py`、`tests/unit/test_sqlite_exception_policy_r4_contract.py`

**Preconditions:**
- `R3` 已完成 `core/services/dashboard_health.py` 的 owner contract。
- 以下共享写集只能串行回写，任何时刻若被 `R4A / R4B / R4C` 或其他波次占用，必须立即停止：
  - `tests/contract/test_no_broad_exception_outside_boundaries.py`
  - `docs/GOVERNANCE_LEDGER.md`
  - `docs/CI_LAYERED_STRATEGY.md`
  - `docs/EXCEPTION_HANDLING.md`
  - `tools/baselines/broad_exception_paths.txt`
  - `tools/guardrail_targets.py`
- `tests/unit/test_runtime_probe_contract.py` 在本计划中只读；若 dashboard policy 需要改这份共享 probe contract，必须停止并转交 `R4A` follow-up。

**Truth Sources:**
- `tools/baselines/broad_exception_paths.txt`
- `tests/contract/test_no_broad_exception_outside_boundaries.py`
- `docs/EXCEPTION_HANDLING.md`
- `tests/contract/test_exception_policy_rollout_contract.py`
- `tests/contract/test_governance_guardrails_contract.py`

## Scope

- 权威生产写集：
  - `services/dashboard/usecases.py`
  - `core/services/dashboard_health.py`
  - `crawler/db/sqlite.py`
- 当前 baseline 已覆盖：
  - `services/dashboard/usecases.py`
- 当前 baseline 未覆盖：
  - `core/services/dashboard_health.py`
  - `crawler/db/sqlite.py`

### Task 1: 锁 dashboard/sqlite baseline gap 与前置

**Files:**
- Create: `tests/contract/test_r4_dashboard_sqlite_scope_contract.py`
- Modify: `docs/EXCEPTION_HANDLING.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Test: `tests/contract/test_r4_dashboard_sqlite_scope_contract.py`

- [ ] **Step 1: 写失败 contract，锁 baseline gap 与 `R3` 前置**
- [ ] **Step 2: 运行合同测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_r4_dashboard_sqlite_scope_contract.py tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_governance_guardrails_contract.py`
- [ ] **Step 3: 回写 docs truth source**
  - 仅在共享写集空闲时串行执行；若共享写集正被其他波次占用，立即停止并等待 handoff。
- [ ] **Step 4: 复跑合同测试**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_r4_dashboard_sqlite_scope_contract.py tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_governance_guardrails_contract.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "docs(exception): 锁定 dashboard/sqlite 分档前置"`

### Task 2: dashboard usecase / health exception policy 分档

**Files:**
- Create: `tests/unit/test_dashboard_exception_policy_r4_contract.py`
- Create: `tests/unit/test_dashboard_health_runtime_probe_r4_contract.py`
- Modify: `services/dashboard/usecases.py`
- Modify: `core/services/dashboard_health.py`
- Modify: `tests/unit/test_dashboard_services_usecase.py`
- Modify: `tests/unit/test_dashboard_stats_usecase.py`
- Modify: `tests/unit/test_dashboard_chart_usecase.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Test: `tests/unit/test_dashboard_exception_policy_r4_contract.py`
- Test: `tests/unit/test_dashboard_health_runtime_probe_r4_contract.py`
- Test: `tests/unit/test_dashboard_services_usecase.py`
- Test: `tests/unit/test_dashboard_stats_usecase.py`
- Test: `tests/unit/test_dashboard_chart_usecase.py`
- Test: `tests/unit/test_runtime_probe_contract.py`
- Test: `tests/contract/test_no_broad_exception_outside_boundaries.py`

- [ ] **Step 1: 写失败测试，锁 services/stats/chart/health refresh 的三档策略，并新增 dashboard 专属 probe contract 覆盖 degraded health 语义**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dashboard_exception_policy_r4_contract.py tests/unit/test_dashboard_health_runtime_probe_r4_contract.py tests/unit/test_dashboard_services_usecase.py tests/unit/test_dashboard_stats_usecase.py tests/unit/test_dashboard_chart_usecase.py tests/unit/test_runtime_probe_contract.py tests/contract/test_no_broad_exception_outside_boundaries.py`
- [ ] **Step 3: 写最小实现并串行回写 baseline**
  - 仅在 `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/EXCEPTION_HANDLING.md`、`docs/GOVERNANCE_LEDGER.md`、`tools/baselines/broad_exception_paths.txt`、`tools/guardrail_targets.py` 全部空闲时串行执行；若任一共享写集正被其他波次占用，立即停止并等待 handoff。
  - `tests/unit/test_runtime_probe_contract.py` 只允许作为只读回归测试；若需要改该共享文件，立即停止并转交 `R4A`。
- [ ] **Step 4: 复跑 baseline / contract / guardrail tests**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dashboard_exception_policy_r4_contract.py tests/unit/test_dashboard_health_runtime_probe_r4_contract.py tests/unit/test_dashboard_services_usecase.py tests/unit/test_dashboard_stats_usecase.py tests/unit/test_dashboard_chart_usecase.py tests/unit/test_runtime_probe_contract.py tests/contract/test_no_broad_exception_outside_boundaries.py tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_governance_guardrails_contract.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(dashboard): 分档 dashboard 异常策略"`

### Task 3: sqlite adapter exception policy 分档

**Files:**
- Create: `tests/unit/test_sqlite_exception_policy_r4_contract.py`
- Modify: `crawler/db/sqlite.py`
- Modify: `tests/unit/test_crawler_sqlite_queue_concurrency.py`
- Modify: `tests/unit/test_crawler_sqlite_endpoint_regressions.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Test: `tests/unit/test_sqlite_exception_policy_r4_contract.py`
- Test: `tests/unit/test_crawler_sqlite_queue_concurrency.py`
- Test: `tests/unit/test_crawler_sqlite_endpoint_regressions.py`
- Test: `tests/contract/test_no_broad_exception_outside_boundaries.py`

- [ ] **Step 1: 写失败测试，锁 open/DDL/WAL/close/capability fallback 的策略档**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_sqlite_exception_policy_r4_contract.py tests/unit/test_crawler_sqlite_queue_concurrency.py tests/unit/test_crawler_sqlite_endpoint_regressions.py tests/contract/test_no_broad_exception_outside_boundaries.py`
- [ ] **Step 3: 写最小实现并串行回写 baseline**
  - 仅在 `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/EXCEPTION_HANDLING.md`、`docs/GOVERNANCE_LEDGER.md`、`tools/baselines/broad_exception_paths.txt`、`tools/guardrail_targets.py` 全部空闲时串行执行；若任一共享写集正被其他波次占用，立即停止并等待 handoff。
- [ ] **Step 4: 复跑 baseline / contract / guardrail tests**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_sqlite_exception_policy_r4_contract.py tests/unit/test_crawler_sqlite_queue_concurrency.py tests/unit/test_crawler_sqlite_endpoint_regressions.py tests/contract/test_no_broad_exception_outside_boundaries.py tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_governance_guardrails_contract.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(crawler): 分档 sqlite 适配异常策略"`

## Stop Conditions

- `R3` 未完成时不得改 `core/services/dashboard_health.py` 的 catch 分档。
- 一旦要扩边到 `services/pages/dashboard_service_loader.py` 或整个 `crawler/*`，立即停止。
- 不允许为了降计数而删掉合理 cleanup / capability probe 边界。
- 一旦实现需要修改 `tests/unit/test_runtime_probe_contract.py`，立即停止并转交 `R4A`；本计划只允许新增/修改 `tests/unit/test_dashboard_health_runtime_probe_r4_contract.py` 这类 dashboard 专属 contract 文件。
- 一旦 `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`docs/EXCEPTION_HANDLING.md`、`tools/baselines/broad_exception_paths.txt` 或 `tools/guardrail_targets.py` 被其他波次占用，立即停止，禁止并行回写共享真相源。
