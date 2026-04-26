# R3A Share Resolver Warn Owner Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 统一 `share_resolver` 预解析子簇的 `warn_once` owner / reason / degraded context，让日志能指向真实 helper owner，同时不越权去做 broad-exception 收窄。

**Architecture:** 以 `pre_resolve.py` 为共享文件入口，先锁 helper owner contract，再统一 hints / explicit tmdb / imdb / cache 降级语义，最后用 degraded/log contract 回归确认消费面没变。`pre_resolve.py` 只做 owner 语义，不碰 baseline 或 `except Exception` 分档。

**Tech Stack:** Python 3.12、pytest、share resolver helper owners、degraded logging contract

---

## 2026-04-26 核查状态

- 状态：`done`
- 已落实：`pre_resolve.py`、`pre_resolve_support.py`、`hints_support.py` 已统一改走本地 `_warn_*` helper，关键 pre-resolve / hints fallback 路径现在都带稳定的 `key/site/reason/degraded`，且 helper-owner contract 不再回流到主入口。
- 未落实：无；专属 `tests/unit/test_share_resolver_warn_owner_r3_contract.py` 已补齐，相关 helper-owner / hotspot / degraded 回归均已通过。
- 关键证据：`application/usecases/share_resolver/pre_resolve.py`、`application/usecases/share_resolver/pre_resolve_support.py`、`application/usecases/share_resolver/hints/hints_support.py`、`tests/unit/test_share_resolver_warn_owner_r3_contract.py`、`tests/unit/test_hints_support_helper_owner_pr291.py`、`tests/unit/test_pre_resolve_support_helper_owner_pr295.py`、`tests/unit/test_pre_resolve_support_cache_helper_owner_pr297.py`、`tests/unit/share_resolver_hotspots_pr16_pre_resolve_hints.py`

**Parent Spec:** `docs/superpowers/specs/2026-04-23-repo-wide-dynamic-boundary-and-exception-backlog-design.md`

## Scope

- 权威生产写集：
  - `application/usecases/share_resolver/pre_resolve.py`
  - `application/usecases/share_resolver/pre_resolve_support.py`
  - `application/usecases/share_resolver/hints/hints_support.py`
- 只读证据文件：
  - `application/usecases/share_resolver/flow_candidate_helpers.py`
  - `application/usecases/share_resolver/pre_resolve_cache.py`

## Hard Gates

- 不修改 `tools/baselines/broad_exception_paths.txt`
- 不修改 `tests/contract/test_no_broad_exception_outside_boundaries.py`
- 不修改 repo 级 broad-exception contract，包括 `tests/contract/test_exception_policy_rollout_contract.py`
- 不把 `pre_resolve.py` 的 broad catch 收窄混进本计划

### Task 1: 锁 helper owner 不回流到 `pre_resolve.py`

**Files:**
- Create: `tests/unit/test_share_resolver_warn_owner_r3_contract.py`
- Modify: `application/usecases/share_resolver/pre_resolve.py`
- Modify: `application/usecases/share_resolver/pre_resolve_support.py`
- Modify: `application/usecases/share_resolver/hints/hints_support.py`
- Modify: `tests/unit/test_hints_support_helper_owner_pr291.py`
- Modify: `tests/unit/test_pre_resolve_support_helper_owner_pr295.py`
- Modify: `tests/unit/test_pre_resolve_support_cache_helper_owner_pr297.py`
- Modify: `tests/unit/share_resolver_hotspots_pr16_pre_resolve_hints.py`
- Test: `tests/unit/test_share_resolver_warn_owner_r3_contract.py`
- Test: `tests/unit/test_hints_support_helper_owner_pr291.py`
- Test: `tests/unit/test_pre_resolve_support_helper_owner_pr295.py`
- Test: `tests/unit/test_pre_resolve_support_cache_helper_owner_pr297.py`
- Test: `tests/unit/share_resolver_hotspots_pr16_pre_resolve_hints.py`

- [ ] **Step 1: 写失败测试，锁 helper owner 不回流到主入口**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_warn_owner_r3_contract.py tests/unit/test_hints_support_helper_owner_pr291.py tests/unit/test_pre_resolve_support_helper_owner_pr295.py tests/unit/test_pre_resolve_support_cache_helper_owner_pr297.py tests/unit/share_resolver_hotspots_pr16_pre_resolve_hints.py`
- [ ] **Step 3: 写最小实现，只统一 `site/key/reason` 命名与 degraded context**
- [ ] **Step 4: 复跑测试并补跑 degraded/log 合同**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_warn_owner_r3_contract.py tests/unit/test_hints_support_helper_owner_pr291.py tests/unit/test_pre_resolve_support_helper_owner_pr295.py tests/unit/test_pre_resolve_support_cache_helper_owner_pr297.py tests/unit/share_resolver_hotspots_pr16_pre_resolve_hints.py tests/unit/test_degraded_result_logging.py tests/contract/test_warn_fail_has_next_steps.py tests/property/test_pre_resolve_properties.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(share_resolver): 统一预解析 warn owner 归因"`

## Stop Conditions

- 一旦需要改 baseline、broad-exception contract 或 `application/usecases/share_resolver/pre_resolve.py` 的 catch 结构，立即停止并转 `R4`。
