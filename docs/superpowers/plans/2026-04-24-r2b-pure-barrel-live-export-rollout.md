# R2B Pure Barrel Live-Export Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `R2` 中真正属于 pure barrel 的 5 个 package root 收成显式 live export barrel，保留 package root import surface，但去掉 `__getattr__ + import_module + globals cache` 这一层运行时代理。

**Architecture:** 先锁 dedup barrel contract，再单独处理 domain barrel 与 storage/logging barrel。所有任务都以“对外 API 名称集合不变，只更换导出机制”为原则，不顺手改业务逻辑或下钻到子系统内部。`web_access/__init__.py` 因为当前承担 lazy runtime facade 与 eager side-effect 风险，已拆到独立的 `R2D` follow-up，不再混入 pure barrel 计划。

**Tech Stack:** Python 3.12、pytest、package root exports、repo-local modularity guardrails

---

## 2026-04-27 核查状态

- 状态：`done`
- 已落实：dedup models/utils、domain tmdb barrel、storage/logging barrel 已收成纯 package live export；`tests/unit/test_dedup_models_utils_barrel_r2_contract.py`、`tests/unit/test_domain_tmdb_barrel_r2_contract.py`、`tests/unit/test_storage_logging_barrel_r2_contract.py` 已锁定对外 API 名称集合不变且不再依赖动态 `__getattr__ + import_module + globals cache`。
- 未落实：无；`web_access/__init__.py` 按计划继续归 R2D runtime facade，不并入 pure barrel。
- 关键证据：`services/dedup/models/__init__.py`、`services/dedup/utils/__init__.py`、`domain/tmdb_match/__init__.py`、`tg_bot/storage/__init__.py`、`core/logging/__init__.py`、`tests/unit/test_dedup_models_utils_barrel_r2_contract.py`、`tests/unit/test_domain_tmdb_barrel_r2_contract.py`、`tests/unit/test_storage_logging_barrel_r2_contract.py`

**Parent Spec:** `docs/superpowers/specs/2026-04-23-repo-wide-dynamic-boundary-and-exception-backlog-design.md`

## Scope

- 权威生产写集只包含：
  - `services/dedup/models/__init__.py`
  - `services/dedup/utils/__init__.py`
  - `domain/tmdb_match/__init__.py`
  - `tg_bot/storage/__init__.py`
  - `core/logging/__init__.py`
- 不自动并入：
  - `services/dedup/__init__.py`
  - `services/dedup/core/__init__.py`
  - `services/dedup/integrations/__init__.py`
  - `integrations/tmdb_match/__init__.py`
  - `web_access/__init__.py`

## Hard Gates

- 只改 barrel/export surface，不改子模块实现。
- 不把 `domain/tmdb_match` 与 `integrations/tmdb_match` 混成一个 plan。
- `web_access/__init__.py` 不在本计划实现范围，必须转交 `R2D`。

## Parallel Execution Topology

- `Task 1` 与 `Task 3` 可以并行。
- `Task 2` 必须单独执行，避免把 domain barrel 与 integration barrel 串味。

### Task 1: 收口 `services/dedup/models/__init__.py` 与 `services/dedup/utils/__init__.py`

**Files:**
- Create: `tests/unit/test_dedup_models_utils_barrel_r2_contract.py`
- Modify: `services/dedup/models/__init__.py`
- Modify: `services/dedup/utils/__init__.py`
- Test: `tests/unit/test_dedup_models_utils_barrel_r2_contract.py`

- [ ] **Step 1: 写失败测试，锁 dedup inner barrel 不再保留动态代理**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_models_utils_barrel_r2_contract.py`
- [ ] **Step 3: 写最小实现，只更换导出机制**
- [ ] **Step 4: 复跑测试并静态确认动态代理残留已清空**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_models_utils_barrel_r2_contract.py`
  - Run: `! rg -n "__getattr__|import_module\\(" services/dedup/models/__init__.py services/dedup/utils/__init__.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(dedup): 收紧 inner barrel live export"`

### Task 2: 收口 `domain/tmdb_match/__init__.py` 的 pure domain barrel

**Files:**
- Create: `tests/unit/test_domain_tmdb_barrel_r2_contract.py`
- Modify: `domain/tmdb_match/__init__.py`
- Test: `tests/unit/test_domain_tmdb_barrel_r2_contract.py`
- Test: `tests/unit/test_tmdb_autopick_structure_pr304.py`
- Test: `tests/unit/test_tmdb_autopick_year_guard.py`

- [ ] **Step 1: 写失败测试，锁 domain barrel 不混入 integration owner**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_domain_tmdb_barrel_r2_contract.py tests/unit/test_tmdb_autopick_structure_pr304.py tests/unit/test_tmdb_autopick_year_guard.py`
- [ ] **Step 3: 写最小实现，只保留 deterministic live export**
- [ ] **Step 4: 复跑测试并静态确认动态代理残留已清空**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_domain_tmdb_barrel_r2_contract.py tests/unit/test_tmdb_autopick_structure_pr304.py tests/unit/test_tmdb_autopick_year_guard.py`
  - Run: `! rg -n "__getattr__|import_module\\(" domain/tmdb_match/__init__.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(tmdb): 收紧领域 barrel 导出"`

### Task 3: 收口 `tg_bot/storage` 与 `core/logging` package root barrel

**Files:**
- Create: `tests/unit/test_storage_logging_barrel_r2_contract.py`
- Modify: `tg_bot/storage/__init__.py`
- Modify: `core/logging/__init__.py`
- Modify: `tests/unit/test_tg_bot_storage_package_live_exports_pr75.py`
- Modify: `tests/unit/test_core_logging_package_live_exports_pr76.py`
- Test: `tests/unit/test_storage_logging_barrel_r2_contract.py`
- Test: `tests/unit/test_tg_bot_storage_package_live_exports_pr75.py`
- Test: `tests/unit/test_core_logging_package_live_exports_pr76.py`

- [ ] **Step 1: 写失败测试，锁 package root 继续保留旧 surface 但去掉动态代理**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_logging_barrel_r2_contract.py tests/unit/test_tg_bot_storage_package_live_exports_pr75.py tests/unit/test_core_logging_package_live_exports_pr76.py`
- [ ] **Step 3: 写最小实现**
- [ ] **Step 4: 复跑测试并静态确认动态代理残留已清空**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_logging_barrel_r2_contract.py tests/unit/test_tg_bot_storage_package_live_exports_pr75.py tests/unit/test_core_logging_package_live_exports_pr76.py`
  - Run: `! rg -n "__getattr__|import_module\\(" tg_bot/storage/__init__.py core/logging/__init__.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(core): 收紧 storage 与 logging barrel"`

## Stop Conditions

- 一旦需要改 `services/dedup/__init__.py`、`services/dedup/core/__init__.py`、`services/dedup/integrations/__init__.py` 或 `integrations/tmdb_match/__init__.py`，立即停止并先补 scope。
- 一旦实现开始下钻 `domain/tmdb_match` 算法子模块或 `core/logging` 日志策略，立即停止。
- 一旦任何任务改变对外 API 名称集合而不只是导出机制，立即停止。
