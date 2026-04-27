# R3E HTTP Other Warn Owner Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 统一 `tg_bot/features/http_other/http_other_usecase.py` 里的会话清理、消息编辑回退、share resolve / cloud115 delegate 调用失败等 warn owner，让日志指向真实 delegate owner，而不是一锅端成 “http_other 失败”。

**Architecture:** 保持现有 live submodule 依赖方向不变，只统一失败路径的 `site/key/reason/degraded context`。不允许回退 stale alias、service shim 或扩边到 callback / handler 结构治理。

**Tech Stack:** Python 3.12、pytest、Telegram bot http_other usecase、degraded logging contract

---

## 2026-04-27 核查状态

- 状态：`done`
- 已落实：`tg_bot/features/http_other/http_other_usecase.py` 中会话清理、消息编辑回退、share resolve / cloud115 delegate 调用失败等 warn owner 已统一为真实 delegate owner，并补齐 `site/key/reason/degraded context`；`tests/unit/test_http_other_warn_owner_r3_contract.py` 已锁定专属 R3 owner contract。
- 未落实：无；本计划没有回退 stale alias、service shim 或扩边到 callback / handler 结构治理。
- 关键证据：`tg_bot/features/http_other/http_other_usecase.py`、`tests/unit/test_http_other_warn_owner_r3_contract.py`、`tests/unit/test_http_other_live_prefixes_pr83.py`、`tests/unit/test_http_other_usecase_direct_share_resolve_pr252.py`、`tests/unit/test_http_other_usecase_direct_cloud115_offline_submit_pr216.py`

**Parent Spec:** `docs/superpowers/specs/2026-04-23-repo-wide-dynamic-boundary-and-exception-backlog-design.md`

## Scope

- 权威生产写集：
  - `tg_bot/features/http_other/http_other_usecase.py`

## Hard Gates

- 不修改 `tools/baselines/broad_exception_paths.txt`
- 不修改 `tests/contract/test_no_broad_exception_outside_boundaries.py`
- 不修改 repo 级 broad-exception contract，包括 `tests/contract/test_exception_policy_rollout_contract.py`
- 不把 `http_other_usecase.py` 的 broad catch 收窄混进本计划

### Task 1: 收口 http_other delegate warn owner

**Files:**
- Create: `tests/unit/test_http_other_warn_owner_r3_contract.py`
- Modify: `tg_bot/features/http_other/http_other_usecase.py`
- Modify: `tests/unit/test_http_other_live_prefixes_pr83.py`
- Modify: `tests/unit/test_http_other_usecase_direct_share_resolve_pr252.py`
- Modify: `tests/unit/test_http_other_usecase_direct_cloud115_offline_submit_pr216.py`
- Modify: `tests/unit/test_http_other_usecase_direct_cross_feature_submodules_pr181.py`
- Modify: `tests/unit/test_http_other_shims_direct_usecase_pr264.py`
- Test: `tests/unit/test_http_other_warn_owner_r3_contract.py`
- Test: `tests/unit/test_http_other_live_prefixes_pr83.py`
- Test: `tests/unit/test_http_other_usecase_direct_share_resolve_pr252.py`
- Test: `tests/unit/test_http_other_usecase_direct_cloud115_offline_submit_pr216.py`
- Test: `tests/unit/test_http_other_usecase_direct_cross_feature_submodules_pr181.py`
- Test: `tests/unit/test_http_other_shims_direct_usecase_pr264.py`
- Test: `tests/unit/test_degraded_result_logging.py`
- Test: `tests/contract/test_warn_fail_has_next_steps.py`

- [ ] **Step 1: 写失败测试，锁 callback/session/edit-message/cross-feature delegate 的 owner 家族**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_http_other_warn_owner_r3_contract.py tests/unit/test_http_other_live_prefixes_pr83.py tests/unit/test_http_other_usecase_direct_share_resolve_pr252.py tests/unit/test_http_other_usecase_direct_cloud115_offline_submit_pr216.py tests/unit/test_http_other_usecase_direct_cross_feature_submodules_pr181.py tests/unit/test_http_other_shims_direct_usecase_pr264.py tests/unit/test_degraded_result_logging.py tests/contract/test_warn_fail_has_next_steps.py`
- [ ] **Step 3: 写最小实现，只统一 warn owner / degraded context**
- [ ] **Step 4: 复跑测试**
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(http_other): 统一 usecase warn owner"`

## Stop Conditions

- 一旦需要修改 `tg_bot/features/http_other/callbacks.py`、`handlers.py`、`tools/baselines/broad_exception_paths.txt`、`tests/contract/test_no_broad_exception_outside_boundaries.py` 或 `tests/contract/test_exception_policy_rollout_contract.py`，立即停止。
