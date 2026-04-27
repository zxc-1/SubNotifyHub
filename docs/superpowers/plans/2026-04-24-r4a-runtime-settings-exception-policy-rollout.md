# R4A Runtime Settings Exception Policy Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `services/runtime/usecases.py` 与 `services/settings/usecases.py` 的 broad-exception 边界按 `fail-fast / degrade-with-log / best-effort` 分档，并把 baseline / 文档 / contract 与运行期 probe 语义对齐。

**Architecture:** 先锁 truth source 与前置依赖，再补 runtime/settings 分档合同，最后串行回写 baseline 与 docs。`services/runtime/usecases.py` 受 `R0` 主责约束，必须先 handoff；未 handoff 前，本计划只能停在 preconditions 与 stop conditions。`tests/unit/test_runtime_probe_contract.py` 在 `R4` 内由本计划单写，其他子计划只能新增各自专属 contract，不能并写这份共享 probe 真相源。

**Tech Stack:** Python 3.12、pytest、exception policy docs、baseline guardrails、runtime probe contract

---

## 2026-04-27 核查状态

- 状态：`done`
- 已落实：R4A 已完成 `services/runtime/usecases.py` 与 `services/settings/usecases.py` 的 runtime/settings exception policy 分档；运行时热应用、notifier/deduper/worker/mediahelp token 同步等可降级路径统一补齐 `exception_policy / degraded / key / site / reason`；settings 快照读取改为 fail-fast，写入、strict reload、rollback 写回与 rollback reload 按策略记录；新增 `tests/contract/test_r4_runtime_settings_scope_contract.py`、`tests/unit/test_runtime_exception_policy_r4_contract.py`、`tests/unit/test_settings_exception_policy_r4_contract.py` 锁定行为。
- 未落实：无；本计划没有修改 `tests/unit/test_runtime_probe_contract.py`，R4D 仍通过 dashboard 专属 probe contract 保持隔离。
- 关键证据：`services/runtime/usecases.py`、`services/settings/usecases.py`、`tests/contract/test_r4_runtime_settings_scope_contract.py`、`tests/unit/test_runtime_exception_policy_r4_contract.py`、`tests/unit/test_settings_exception_policy_r4_contract.py`、`tests/contract/test_no_broad_exception_outside_boundaries.py`

**Parent Spec:** `docs/superpowers/specs/2026-04-23-repo-wide-dynamic-boundary-and-exception-backlog-design.md`

**Truth Sources:**
- `tools/baselines/broad_exception_paths.txt`
- `tests/contract/test_no_broad_exception_outside_boundaries.py`
- `docs/EXCEPTION_HANDLING.md`
- `tests/contract/test_exception_policy_rollout_contract.py`
- `tests/contract/test_governance_guardrails_contract.py`

**Preconditions:**
- `R0` 对 `services/runtime/usecases.py` 已 handoff。
- 所有共享写集必须串行回写：
  - `tests/contract/test_no_broad_exception_outside_boundaries.py`
  - `docs/GOVERNANCE_LEDGER.md`
  - `docs/CI_LAYERED_STRATEGY.md`
  - `docs/EXCEPTION_HANDLING.md`
  - `tools/baselines/broad_exception_paths.txt`
  - `tools/guardrail_targets.py`
- `tests/unit/test_runtime_probe_contract.py` 由 `R4A` 单写；`R4D` 若需要 probe 侧新增 coverage，必须新建 dashboard 专属 contract 文件，不得并写该共享文件。

## Scope

- 权威生产写集：
  - `services/runtime/usecases.py`
  - `services/settings/usecases.py`
- 当前 baseline 已覆盖这 2 个文件，但仅说明“在扫描面里”，不等于三档策略已经正确。

### Task 1: 锁 runtime/settings truth source 与分档前置

**Files:**
- Create: `tests/contract/test_r4_runtime_settings_scope_contract.py`
- Modify: `docs/EXCEPTION_HANDLING.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Test: `tests/contract/test_r4_runtime_settings_scope_contract.py`
- Test: `tests/contract/test_exception_policy_rollout_contract.py`
- Test: `tests/contract/test_governance_guardrails_contract.py`

- [ ] **Step 1: 写失败 contract，锁 runtime/settings scope、truth source 与 `R0` handoff 前置**
- [ ] **Step 2: 运行合同测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_r4_runtime_settings_scope_contract.py tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_governance_guardrails_contract.py`
- [ ] **Step 3: 回写 docs truth source，不动 baseline**
- [ ] **Step 4: 复跑合同测试**
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "docs(exception): 锁定 runtime/settings 分档前置"`

### Task 2: runtime usecase exception policy 分档

**Files:**
- Create: `tests/unit/test_runtime_exception_policy_r4_contract.py`
- Modify: `services/runtime/usecases.py`
- Modify: `tests/unit/test_runtime_probe_contract.py`
- Test: `tests/unit/test_runtime_exception_policy_r4_contract.py`
- Test: `tests/unit/test_runtime_probe_contract.py`

- [ ] **Step 1: 写失败测试，锁 formal probe、runtime apply、reload 的策略分档**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_runtime_exception_policy_r4_contract.py tests/unit/test_runtime_probe_contract.py`
- [ ] **Step 3: 写最小实现**
  - `tests/unit/test_runtime_probe_contract.py` 仅允许本计划串行回写；若其他波次试图并写该共享文件，立即停止并回收到 `R4A` 单写。
  - formal probe 保持 machine contract。
  - 不把 fatal runtime apply 错误降级成 best-effort。
- [ ] **Step 4: 复跑测试**
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(runtime): 分档运行时异常策略"`

### Task 3: settings usecase exception policy 分档与 baseline 对齐

**Files:**
- Create: `tests/unit/test_settings_exception_policy_r4_contract.py`
- Modify: `services/settings/usecases.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Test: `tests/unit/test_settings_exception_policy_r4_contract.py`
- Test: `tests/contract/test_no_broad_exception_outside_boundaries.py`

- [ ] **Step 1: 写失败测试，锁读取、写入、reload、rollback、runtime apply 的策略边界**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_settings_exception_policy_r4_contract.py tests/contract/test_no_broad_exception_outside_boundaries.py`
- [ ] **Step 3: 写最小实现并串行回写 baseline**
  - 仅在 `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/EXCEPTION_HANDLING.md`、`docs/GOVERNANCE_LEDGER.md`、`tools/baselines/broad_exception_paths.txt`、`tools/guardrail_targets.py` 全部空闲时串行执行；若任一共享写集被 `R4B / R4C / R4D` 或其他波次占用，立即停止并等待 handoff。
- [ ] **Step 4: 复跑 baseline / contract / guardrail tests**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_governance_guardrails_contract.py tests/unit/test_settings_exception_policy_r4_contract.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(settings): 分档设置读写异常策略"`

## Stop Conditions

- `R0` 未 handoff 时，不得改 `services/runtime/usecases.py`。
- 一旦要扩边到 `admin/routes_config.py`、`services/admin_config/*`，立即停止。
- 一旦其他波次试图修改 `tests/unit/test_runtime_probe_contract.py`，立即停止并收回为 `R4A` 单写；`R4D` 不得并写该共享 runtime probe contract。
- `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`docs/EXCEPTION_HANDLING.md`、`tools/baselines/broad_exception_paths.txt`、`tools/guardrail_targets.py` 任一被其他波次占用，立即停止，禁止并行回写共享真相源。
