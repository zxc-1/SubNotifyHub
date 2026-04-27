# R3D TMDB Match Warn Owner Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `integrations/tmdb_match/search.py` 的 `warn_once` / ignored warning owner 归因收清楚，区分 year parse、cache read/write、参数构建、配置读取等降级来源。

**Architecture:** 只收口 `search.py` 的 optional capability degrade 语义，不改 `domain/tmdb_match` barrel，不改 broad catch 基线。验证以 degraded/logging contract 为主，辅以现有 `tmdb_search_logging` 行为锁。

**Tech Stack:** Python 3.12、pytest、TMDB search integration、degraded logging contract

---

## 2026-04-27 核查状态

- 状态：`done`
- 已落实：`integrations/tmdb_match/search.py` 已按年份解析、cache read/write、参数构建、配置读取等 optional capability degrade 来源拆分稳定 owner / reason / degraded context；`tests/unit/test_tmdb_search_warn_owner_r3_contract.py` 已锁定专属 R3 owner contract。
- 未落实：无；本计划没有改 `domain/tmdb_match` barrel，也没有改 broad catch 基线。
- 关键证据：`integrations/tmdb_match/search.py`、`tests/unit/test_tmdb_search_warn_owner_r3_contract.py`、`tests/unit/test_tmdb_search_logging.py`

**Parent Spec:** `docs/superpowers/specs/2026-04-23-repo-wide-dynamic-boundary-and-exception-backlog-design.md`

## Scope

- 权威生产写集：
  - `integrations/tmdb_match/search.py`

## Hard Gates

- 不修改 `tools/baselines/broad_exception_paths.txt`
- 不修改 `tests/contract/test_no_broad_exception_outside_boundaries.py`
- 不修改 repo 级 broad-exception contract，包括 `tests/contract/test_exception_policy_rollout_contract.py`
- 不把 `integrations/tmdb_match/search.py` 的 broad catch 收窄混进本计划

### Task 1: 统一 TMDB search warn owner / degraded context

**Files:**
- Create: `tests/unit/test_tmdb_search_warn_owner_r3_contract.py`
- Modify: `integrations/tmdb_match/search.py`
- Modify: `tests/unit/test_tmdb_search_logging.py`
- Test: `tests/unit/test_tmdb_search_warn_owner_r3_contract.py`
- Test: `tests/unit/test_tmdb_search_logging.py`
- Test: `tests/unit/test_degraded_result_logging.py`
- Test: `tests/contract/test_warn_fail_has_next_steps.py`

- [ ] **Step 1: 写失败测试，锁 year parse、cache read/write、search config、build params 各自 owner**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_search_warn_owner_r3_contract.py tests/unit/test_tmdb_search_logging.py tests/unit/test_degraded_result_logging.py tests/contract/test_warn_fail_has_next_steps.py`
- [ ] **Step 3: 写最小实现，只统一 owner/reason/degraded context**
- [ ] **Step 4: 复跑测试**
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(tmdb_match): 统一搜索 warn owner"`

## Stop Conditions

- 一旦需要改 `domain/tmdb_match/__init__.py`、`tools/baselines/broad_exception_paths.txt`、`tests/contract/test_no_broad_exception_outside_boundaries.py` 或 `tests/contract/test_exception_policy_rollout_contract.py`，立即停止。
