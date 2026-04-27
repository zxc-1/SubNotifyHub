# R3B Bootstrap Warn Owner Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `bootstrap/bootstrap_wiring.py` 中启动期、best-effort 回滚、post-send 通知链的 `warn_once` owner / reason / degraded context 收清楚，不把 fatal path 误改成 degrade-with-log。

**Architecture:** 先按 owner 家族拆分 warn 点，再统一 `_ignored_warning(...)` 与裸 `warn_once(...)` 的口径，最后用 degraded/log contract 与启动静默失败合同回归。该计划只收口归因，不重写 fail-fast / broad catch 分档。

**Tech Stack:** Python 3.12、pytest、bootstrap wiring、degraded logging contract

---

## 2026-04-27 核查状态

- 状态：`done`
- 已落实：`bootstrap/bootstrap_wiring.py` 的启动期、best-effort 回滚与 post-send 通知 warn owner 已收成稳定 `bootstrap:*` owner / reason / degraded context；`tests/unit/test_bootstrap_warn_owner_r3_contract.py` 已锁定专属 owner contract。
- 未落实：无；本计划没有改写 fail-fast / broad catch 分档。
- 关键证据：`bootstrap/bootstrap_wiring.py`、`tests/unit/test_bootstrap_warn_owner_r3_contract.py`、`tests/unit/crawler/test_pr51_no_silent_fallbacks.py`

**Parent Spec:** `docs/superpowers/specs/2026-04-23-repo-wide-dynamic-boundary-and-exception-backlog-design.md`

## Scope

- 权威生产写集：
  - `bootstrap/bootstrap_wiring.py`

## Hard Gates

- 不修改 broad-exception baseline / contract。
- 不修改 repo 级 broad-exception contract，包括 `tests/contract/test_exception_policy_rollout_contract.py`
- 不把 fatal startup path 改成 degraded path。

### Task 1: 拆分 bootstrap warn owner 家族

**Files:**
- Create: `tests/unit/test_bootstrap_warn_owner_r3_contract.py`
- Modify: `bootstrap/bootstrap_wiring.py`
- Modify: `tests/unit/crawler/test_pr51_no_silent_fallbacks.py`
- Test: `tests/unit/test_bootstrap_warn_owner_r3_contract.py`
- Test: `tests/unit/crawler/test_pr51_no_silent_fallbacks.py`
- Test: `tests/unit/test_degraded_result_logging.py`
- Test: `tests/contract/test_warn_fail_has_next_steps.py`

- [ ] **Step 1: 写失败测试，锁初始化辅助失败、状态绑定失败、post-send best-effort 失败、plugin/registry 退化各自归属**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_bootstrap_warn_owner_r3_contract.py tests/unit/crawler/test_pr51_no_silent_fallbacks.py tests/unit/test_degraded_result_logging.py tests/contract/test_warn_fail_has_next_steps.py`
- [ ] **Step 3: 写最小实现，只统一 owner / reason / degraded context**
- [ ] **Step 4: 复跑测试**
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(bootstrap): 统一启动链 warn owner 归因"`

## Stop Conditions

- 一旦需要修改 `tools/baselines/broad_exception_paths.txt`、`tests/contract/test_no_broad_exception_outside_boundaries.py` 或 `tests/contract/test_exception_policy_rollout_contract.py`，立即停止并转 `R4`。
