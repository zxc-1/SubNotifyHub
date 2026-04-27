# R4C Share Resolver Callback Exception Policy Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `pre_resolve.py` 与 `callbacks.py` 的 broad-exception 边界拆成可解释的策略档位，让启发式降级、外部查询失败、UI ack、cleanup 等路径各归其类。

**Architecture:** 先锁 `R3` owner contract 前置，再分别处理 `pre_resolve.py` 与 `callbacks.py`。`pre_resolve.py` 必须等 `R3` owner/reason/degraded context 完成后，才允许做 catch 收窄；`callbacks.py` 当前不在 baseline 扫描面里，本计划必须显式补 baseline gap。

**Tech Stack:** Python 3.12、pytest、share resolver pre-resolve、share callbacks pipeline、baseline guardrails

---

## 2026-04-27 核查状态

- 状态：`done`
- 已落实：R4C 已完成 share resolver pre-resolve 与 TG 分享回调的 exception policy 分档；`tests/contract/test_r4_share_callback_scope_contract.py`、`tests/unit/test_pre_resolve_exception_policy_r4_contract.py`、`tests/unit/test_share_callbacks_exception_policy_r4_contract.py` 已锁定 R3 handoff、callbacks baseline gap 与策略分档。
- 未落实：无；`callback_compat.py`、`service.py` 与其他 `share_resolver/*` 文件未被 R4C 扩边回写。
- 关键证据：`application/usecases/share_resolver/pre_resolve.py`、`tg_bot/features/share/callbacks.py`、`tools/baselines/broad_exception_paths.txt`、`tests/contract/test_r4_share_callback_scope_contract.py`、`tests/unit/test_pre_resolve_exception_policy_r4_contract.py`、`tests/unit/test_share_callbacks_exception_policy_r4_contract.py`

**Preconditions:**
- `R3` 已完成 `application/usecases/share_resolver/pre_resolve.py` 的 owner contract。
- 以下共享写集只能串行回写，任何时刻若被 `R4A / R4B / R4D` 或其他波次占用，必须立即停止：
  - `tests/contract/test_no_broad_exception_outside_boundaries.py`
  - `docs/GOVERNANCE_LEDGER.md`
  - `docs/CI_LAYERED_STRATEGY.md`
  - `docs/EXCEPTION_HANDLING.md`
  - `tools/baselines/broad_exception_paths.txt`
  - `tools/guardrail_targets.py`

**Truth Sources:**
- `tools/baselines/broad_exception_paths.txt`
- `tests/contract/test_no_broad_exception_outside_boundaries.py`
- `docs/EXCEPTION_HANDLING.md`
- `tests/contract/test_exception_policy_rollout_contract.py`
- `tests/contract/test_governance_guardrails_contract.py`

## Scope

- 权威生产写集：
  - `application/usecases/share_resolver/pre_resolve.py`
  - `tg_bot/features/share/callbacks.py`
- 当前 baseline 已覆盖：
  - `application/usecases/share_resolver/pre_resolve.py`
- 当前 baseline 未覆盖：
  - `tg_bot/features/share/callbacks.py`

### Task 1: 锁 share-resolver/callback baseline gap 与前置

**Files:**
- Create: `tests/contract/test_r4_share_callback_scope_contract.py`
- Modify: `docs/EXCEPTION_HANDLING.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Test: `tests/contract/test_r4_share_callback_scope_contract.py`

- [ ] **Step 1: 写失败 contract，锁 `R3` 前置与 baseline gap**
- [ ] **Step 2: 运行合同测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_r4_share_callback_scope_contract.py tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_governance_guardrails_contract.py`
- [ ] **Step 3: 回写 docs truth source**
  - 仅在共享写集空闲时串行执行；若共享写集正被其他波次占用，立即停止并等待 handoff。
- [ ] **Step 4: 复跑合同测试**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_r4_share_callback_scope_contract.py tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_governance_guardrails_contract.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "docs(exception): 锁定 share resolver/callback 分档前置"`

### Task 2: `pre_resolve.py` exception policy 分档

**Files:**
- Create: `tests/unit/test_pre_resolve_exception_policy_r4_contract.py`
- Modify: `application/usecases/share_resolver/pre_resolve.py`
- Modify: `tests/unit/test_pre_resolve_delegate_pr17.py`
- Modify: `tests/unit/test_pre_resolve_imdb_conflict_tv_vs_movie.py`
- Test: `tests/unit/test_pre_resolve_exception_policy_r4_contract.py`
- Test: `tests/unit/test_pre_resolve_delegate_pr17.py`
- Test: `tests/unit/test_pre_resolve_imdb_conflict_tv_vs_movie.py`

- [ ] **Step 1: 写失败测试，区分启发式降级、cache miss、外部查询失败、实现 bug 的策略档**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_pre_resolve_exception_policy_r4_contract.py tests/unit/test_pre_resolve_delegate_pr17.py tests/unit/test_pre_resolve_imdb_conflict_tv_vs_movie.py`
- [ ] **Step 3: 写最小实现，基于 `R3` owner contract 收窄 broad catch**
- [ ] **Step 4: 复跑测试**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_pre_resolve_exception_policy_r4_contract.py tests/unit/test_pre_resolve_delegate_pr17.py tests/unit/test_pre_resolve_imdb_conflict_tv_vs_movie.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(share_resolver): 分档预解析异常策略"`

### Task 3: `callbacks.py` exception policy 分档与 baseline 补齐

**Files:**
- Create: `tests/unit/test_share_callbacks_exception_policy_r4_contract.py`
- Modify: `tg_bot/features/share/callbacks.py`
- Modify: `tests/unit/test_share_callbacks_pr2.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Test: `tests/unit/test_share_callbacks_exception_policy_r4_contract.py`
- Test: `tests/unit/test_share_callbacks_pr2.py`
- Test: `tests/contract/test_no_broad_exception_outside_boundaries.py`

- [ ] **Step 1: 写失败测试，区分 UI ack、pending choice、commit pipeline、background spawn、cleanup 的策略档**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_exception_policy_r4_contract.py tests/unit/test_share_callbacks_pr2.py tests/contract/test_no_broad_exception_outside_boundaries.py`
- [ ] **Step 3: 写最小实现并串行回写 baseline**
  - 仅在 `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/EXCEPTION_HANDLING.md`、`docs/GOVERNANCE_LEDGER.md`、`tools/baselines/broad_exception_paths.txt`、`tools/guardrail_targets.py` 全部空闲时串行执行；若任一共享写集正被其他波次占用，立即停止并等待 handoff。
- [ ] **Step 4: 复跑 baseline / contract / guardrail tests**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_exception_policy_r4_contract.py tests/unit/test_share_callbacks_pr2.py tests/contract/test_no_broad_exception_outside_boundaries.py tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_governance_guardrails_contract.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(share): 分档回调主链异常策略"`

## Stop Conditions

- `R3` 未完成时不得改 `pre_resolve.py` 的 catch 分档。
- 一旦需要触碰 `callback_compat.py`、`service.py` 或其他 `share_resolver/*` 文件，立即停止并先补 scope。
- 一旦 `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`docs/EXCEPTION_HANDLING.md`、`tools/baselines/broad_exception_paths.txt` 或 `tools/guardrail_targets.py` 被其他波次占用，立即停止，禁止并行回写共享真相源。
