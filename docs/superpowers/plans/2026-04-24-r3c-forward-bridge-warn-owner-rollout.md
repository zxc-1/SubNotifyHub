# R3C Forward Bridge Warn Owner Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `forward_bridge/state.py` 主链的恢复、持久化、关闭流程 warn owner 收清楚，让 `persist_failed / restore_failed / restore_item_failed` 等语义稳定，不再混用 generic `ignored:*`。

**Architecture:** 仅锚 `forward_bridge/state.py` 主链，统一 `warn_once` 的 `site/key/reason` 和 degraded context；legacy attr facade 合同只复用不重写，避免把 facade 治理或 broad-exception 治理混进来。

**Tech Stack:** Python 3.12、pytest、forward bridge state lifecycle、degraded logging contract

---

## 2026-04-27 核查状态

- 状态：`done`
- 已落实：`forward_bridge/state.py` 的 runtime config parse、pending persist / restore / restore item、shutdown close / persist cleanup、register_task、clear_pending、mark_pending、cancel_task、pending_active、`_tick_loop` 与 `get_token_expiry` 路径都已改成稳定的 `forward_state:*` owner / reason，并补上 degraded context；新增静态合同保证 state lifecycle 不再回落到 generic `biz.warn_once(...)` 或 `ignored:*` owner。
- 未落实：无；专属 `tests/unit/test_forward_bridge_warn_owner_r3_contract.py` 已补齐，state lifecycle 与静态 owner 回归已通过。
- 关键证据：`forward_bridge/state.py`、`tests/unit/test_forward_bridge_warn_owner_r3_contract.py`

**Parent Spec:** `docs/superpowers/specs/2026-04-23-repo-wide-dynamic-boundary-and-exception-backlog-design.md`

## Scope

- 权威生产写集：
  - `forward_bridge/state.py`

## Hard Gates

- 不修改 `tools/baselines/broad_exception_paths.txt`
- 不修改 `tests/contract/test_no_broad_exception_outside_boundaries.py`
- 不修改 repo 级 broad-exception contract，包括 `tests/contract/test_exception_policy_rollout_contract.py`
- 不把 `forward_bridge/state.py` 的 broad catch 收窄混进本计划

### Task 1: 收口 state lifecycle warn owner

**Files:**
- Create: `tests/unit/test_forward_bridge_warn_owner_r3_contract.py`
- Modify: `forward_bridge/state.py`
- Modify: `tests/unit/test_forward_bridge_subscription_facades.py`
- Modify: `tests/unit/test_forward_bridge_route_split.py`
- Test: `tests/unit/test_forward_bridge_warn_owner_r3_contract.py`
- Test: `tests/unit/test_forward_bridge_subscription_facades.py`
- Test: `tests/unit/test_forward_bridge_route_split.py`
- Test: `tests/contract/test_forward_bridge_legacy_attr_boundary.py`
- Test: `tests/unit/test_degraded_result_logging.py`
- Test: `tests/contract/test_warn_fail_has_next_steps.py`

- [ ] **Step 1: 写失败测试，区分 `persist_failed`、`restore_failed`、runtime config parse 失败等 owner**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_warn_owner_r3_contract.py tests/unit/test_forward_bridge_subscription_facades.py tests/unit/test_forward_bridge_route_split.py tests/contract/test_forward_bridge_legacy_attr_boundary.py tests/unit/test_degraded_result_logging.py tests/contract/test_warn_fail_has_next_steps.py`
- [ ] **Step 3: 写最小实现，只改 warn owner / degraded context**
- [ ] **Step 4: 复跑测试**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_warn_owner_r3_contract.py tests/unit/test_forward_bridge_subscription_facades.py tests/unit/test_forward_bridge_route_split.py tests/contract/test_forward_bridge_legacy_attr_boundary.py tests/unit/test_degraded_result_logging.py tests/contract/test_warn_fail_has_next_steps.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(forward_bridge): 统一状态流 warn owner"`

## Stop Conditions

- 一旦需要改 `forward_bridge/http_client.py` 的 facade contract、`tools/baselines/broad_exception_paths.txt`、`tests/contract/test_no_broad_exception_outside_boundaries.py` 或 `tests/contract/test_exception_policy_rollout_contract.py`，立即停止。
