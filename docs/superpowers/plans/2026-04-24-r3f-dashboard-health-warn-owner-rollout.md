# R3F Dashboard Health Warn Owner Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `core/services/dashboard_health.py` 中 generic `ignored:*` 风格的 warn owner 收成具体 service / phase 语义，并与 dashboard usecase 的 degraded consumer contract 对齐。

**Architecture:** 以 `dashboard_health.py` 为主责，`services/dashboard/usecases.py` 只作为消费契约回归证据。R3 只修 owner / reason / degraded context，不做 broad catch 收窄。

**Tech Stack:** Python 3.12、pytest、dashboard health service、runtime probe contract、degraded logging contract

---

## 2026-04-26 核查状态

- 状态：`done`
- 已落实：`core/services/dashboard_health.py` 已把 `_init_state`、state store、interval override、首次执行、周期执行、stop signal 这些路径统一收成稳定的 `dashboard_health:*` owner / reason，并补上 degraded context；dashboard 消费侧与 runtime probe 回归继续保持通过。
- 未落实：无；专属 `tests/unit/test_dashboard_health_warn_owner_r3_contract.py` 已补齐。
- 关键证据：`core/services/dashboard_health.py`、`tests/unit/test_dashboard_health_warn_owner_r3_contract.py`、`tests/unit/test_dashboard_services_usecase.py`、`tests/unit/test_dashboard_stats_usecase.py`、`tests/unit/test_runtime_probe_contract.py`

**Parent Spec:** `docs/superpowers/specs/2026-04-23-repo-wide-dynamic-boundary-and-exception-backlog-design.md`

## Scope

- 权威生产写集：
  - `core/services/dashboard_health.py`

## Hard Gates

- 不修改 `tools/baselines/broad_exception_paths.txt`
- 不修改 `tests/contract/test_no_broad_exception_outside_boundaries.py`
- 不修改 repo 级 broad-exception contract，包括 `tests/contract/test_exception_policy_rollout_contract.py`
- 不把 `core/services/dashboard_health.py` 的 broad catch 收窄混进本计划

### Task 1: 清理 generic warn owner，保持 dashboard consumer contract 稳定

**Files:**
- Create: `tests/unit/test_dashboard_health_warn_owner_r3_contract.py`
- Modify: `core/services/dashboard_health.py`
- Modify: `tests/unit/test_dashboard_services_usecase.py`
- Modify: `tests/unit/test_dashboard_stats_usecase.py`
- Modify: `tests/unit/test_runtime_probe_contract.py`
- Test: `tests/unit/test_dashboard_health_warn_owner_r3_contract.py`
- Test: `tests/unit/test_dashboard_services_usecase.py`
- Test: `tests/unit/test_dashboard_stats_usecase.py`
- Test: `tests/unit/test_runtime_probe_contract.py`
- Test: `tests/unit/test_degraded_result_logging.py`
- Test: `tests/contract/test_warn_fail_has_next_steps.py`

- [ ] **Step 1: 写失败测试，锁 `_init_state`、`_update_service`、`__init__` 等 generic owner 不再模糊**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dashboard_health_warn_owner_r3_contract.py tests/unit/test_dashboard_services_usecase.py tests/unit/test_dashboard_stats_usecase.py tests/unit/test_runtime_probe_contract.py tests/unit/test_degraded_result_logging.py tests/contract/test_warn_fail_has_next_steps.py`
- [ ] **Step 3: 写最小实现，只统一 owner / reason / degraded context**
- [ ] **Step 4: 复跑测试**
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(dashboard): 统一 health warn owner"`

## Stop Conditions

- 一旦需要修改 `services/dashboard/usecases.py` 的 broad catch、`tools/baselines/broad_exception_paths.txt`、`tests/contract/test_no_broad_exception_outside_boundaries.py` 或 `tests/contract/test_exception_policy_rollout_contract.py`，立即停止并转 `R4`。
