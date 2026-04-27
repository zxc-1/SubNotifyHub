# R2A Cloud115 Pseudo-Facade Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `tg_bot/features/cloud115` 子簇的 3 个 pseudo-facade 收成显式 live export / thin compat seam，不再让 facade 同时承担 runtime side-effect、prefix truth source、persistence owner 和 callback flow owner。

**Architecture:** 先补 package root / service facade / offline confirm 的失败合同，再分别收口 `__init__.py`、`service.py`、`offline_file_confirm.py`。保持历史 import surface、live prefix contract 与 runtime 配置入口不变，但不允许继续把这 3 个文件当“万能中转站”。

**Tech Stack:** Python 3.12、pytest、Telegram bot feature modules、repo-local modularity guardrails

---

## 2026-04-27 核查状态

- 状态：`done`
- 已落实：`tg_bot/features/cloud115/__init__.py`、`tg_bot/features/cloud115/service.py`、`tg_bot/features/cloud115/offline_file_confirm.py` 已按 R2A 收成显式 live export / thin compat seam；`tests/unit/test_cloud115_package_r2_contract.py`、`tests/unit/test_cloud115_service_r2_contract.py`、`tests/unit/test_cloud115_offline_file_confirm_r2_contract.py` 已锁定 package root、service facade 与 offline confirm 兼容边界。
- 未落实：无；Cloud115 cross-feature 子簇仍与 R1 入口 root 隔离。
- 关键证据：`tg_bot/features/cloud115/__init__.py`、`tg_bot/features/cloud115/service.py`、`tg_bot/features/cloud115/offline_file_confirm.py`、`tests/unit/test_cloud115_package_r2_contract.py`、`tests/unit/test_cloud115_service_r2_contract.py`、`tests/unit/test_cloud115_offline_file_confirm_r2_contract.py`

**Parent Spec:** `docs/superpowers/specs/2026-04-23-repo-wide-dynamic-boundary-and-exception-backlog-design.md`

**Preconditions:**
- `R1` 已 handoff，`tg_bot/app/*` 入口 root 不再与本计划并写。
- 本计划只做 `R2` pseudo-facade 治理；`warn_once` owner 归因与 broad-exception 分档分别交 `R3 / R4`。

## Scope

- 权威生产写集只包含：
  - `tg_bot/features/cloud115/__init__.py`
  - `tg_bot/features/cloud115/service.py`
  - `tg_bot/features/cloud115/offline_file_confirm.py`
- 不自动扩边到：
  - `tg_bot/features/cloud115/dir_browser.py`
  - `tg_bot/features/cloud115/qr_login.py`
  - `tg_bot/features/cloud115/queue.py`
  - `tg_bot/features/cloud115/templates.py`
- `service.py` 当前承载 `configure_cloud115_runtime(...)` 运行期副作用；本计划允许保留该入口，但不允许顺手拆出新的生产文件。若必须新建 runtime owner 文件才能成立，立即停止并回到 follow-up design。

## Hard Gates

- 不修改 `tg_bot/app/*`、`tg_bot/features/share/*`、`forward_bridge/*`、`services/runtime/*`。
- 不借 pseudo-facade 治理顺手改 broad catch、`warn_once`、fallback policy。
- 所有静态扫描都只针对本计划权威写集，不允许用全仓 `rg` 结果伪装完成。

## Parallel Execution Topology

- `Task 1` 必须先于 `Task 2/3`，先锁 package root contract。
- `Task 2` 与 `Task 3` 可以并行，但若 `offline_file_confirm.py` 仍依赖 `service.py` 的 stale export，则改为串行。

### Task 1: 收口 `tg_bot/features/cloud115/__init__.py` 的 package root live export

**Files:**
- Create: `tests/unit/test_cloud115_package_r2_contract.py`
- Modify: `tg_bot/features/cloud115/__init__.py`
- Modify: `tests/unit/test_cloud115_package_live_exports_pr48.py`
- Modify: `tests/unit/test_cloud115_package_prefix_live_exports_pr79.py`
- Modify: `tests/unit/test_cloud115_package_direct_callback_flows_pr203.py`
- Modify: `tests/unit/test_cloud115_package_direct_persistence_exports_pr225.py`
- Test: `tests/unit/test_cloud115_package_r2_contract.py`
- Test: `tests/unit/test_cloud115_package_live_exports_pr48.py`
- Test: `tests/unit/test_cloud115_package_prefix_live_exports_pr79.py`
- Test: `tests/unit/test_cloud115_package_direct_callback_flows_pr203.py`
- Test: `tests/unit/test_cloud115_package_direct_persistence_exports_pr225.py`

- [ ] **Step 1: 写失败测试，锁 package root 只保留 live export / thin wrapper**
- [ ] **Step 2: 运行定向测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_package_r2_contract.py tests/unit/test_cloud115_package_live_exports_pr48.py tests/unit/test_cloud115_package_prefix_live_exports_pr79.py tests/unit/test_cloud115_package_direct_callback_flows_pr203.py tests/unit/test_cloud115_package_direct_persistence_exports_pr225.py`
  - Expected: FAIL，失败点集中在 `__init__.py` 仍通过动态桥接或 stale owner 暴露 callback / persistence / prefix truth source。
- [ ] **Step 3: 写最小实现**
  - 仅保留 package root 公开 import surface。
  - callback wrapper 直连 canonical callback flow 子模块。
  - persistence export 直连 canonical persistence 子模块。
  - prefix export 继续走 live prefix truth source。
- [ ] **Step 4: 复跑测试并做静态确认**
  - Run: `rg -n "__getattr__|import_module\\(" tg_bot/features/cloud115/__init__.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(cloud115): 收紧包级伪 facade 边界"`

### Task 2: 压缩 `tg_bot/features/cloud115/service.py` 的 compat facade，但保留 runtime side-effect 入口

**Files:**
- Create: `tests/unit/test_cloud115_service_r2_contract.py`
- Modify: `tg_bot/features/cloud115/service.py`
- Modify: `tests/unit/test_cloud115_service_live_exports_pr80.py`
- Modify: `tests/unit/test_cloud115_service_direct_storage_submodules_pr234.py`
- Modify: `tests/unit/test_cloud115_service_direct_offline_submit_submodules_pr237.py`
- Test: `tests/unit/test_cloud115_service_r2_contract.py`
- Test: `tests/unit/test_cloud115_service_live_exports_pr80.py`
- Test: `tests/unit/test_cloud115_service_direct_storage_submodules_pr234.py`
- Test: `tests/unit/test_cloud115_service_direct_offline_submit_submodules_pr237.py`

- [ ] **Step 1: 写失败测试，锁 `service.py` 不再承担万能聚合 owner**
- [ ] **Step 2: 运行定向测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_service_r2_contract.py tests/unit/test_cloud115_service_live_exports_pr80.py tests/unit/test_cloud115_service_direct_storage_submodules_pr234.py tests/unit/test_cloud115_service_direct_offline_submit_submodules_pr237.py`
- [ ] **Step 3: 写最小实现**
  - 保留历史兼容 import surface。
  - `configure_cloud115_runtime(...)` 仍留在 `service.py`，但其余业务 owner 改为直连 canonical 子模块。
  - 若发现必须新增生产文件才能隔离 runtime 入口，立即停止并回到 follow-up design。
- [ ] **Step 4: 复跑测试并做静态确认**
  - Run: `rg -n "__getattr__|import_module\\(" tg_bot/features/cloud115/service.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(cloud115): 收紧服务 facade 出口"`

### Task 3: 收口 `tg_bot/features/cloud115/offline_file_confirm.py` 的 prefix / user-settings / submit seam

**Files:**
- Create: `tests/unit/test_cloud115_offline_file_confirm_r2_contract.py`
- Modify: `tg_bot/features/cloud115/offline_file_confirm.py`
- Modify: `tests/unit/test_cloud115_offline_file_confirm_live_prefix_pr81.py`
- Modify: `tests/unit/test_cloud115_offline_file_confirm_direct_user_settings_pr137.py`
- Test: `tests/unit/test_cloud115_offline_file_confirm_r2_contract.py`
- Test: `tests/unit/test_cloud115_offline_file_confirm_live_prefix_pr81.py`
- Test: `tests/unit/test_cloud115_offline_file_confirm_direct_user_settings_pr137.py`

- [ ] **Step 1: 写失败测试，锁 offline confirm 直连 canonical 子模块**
- [ ] **Step 2: 运行定向测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_file_confirm_r2_contract.py tests/unit/test_cloud115_offline_file_confirm_live_prefix_pr81.py tests/unit/test_cloud115_offline_file_confirm_direct_user_settings_pr137.py`
- [ ] **Step 3: 写最小实现**
  - `FILE_CB_PREFIX` 必须继续走 live prefix。
  - 用户设置、offdir picker、offline submit 依赖都改走 canonical 子模块。
  - 不顺手改该文件里的 broad catch；异常分档交 `R4`。
- [ ] **Step 4: 复跑测试并做静态确认**
  - Run: `rg -n "__getattr__|import_module\\(" tg_bot/features/cloud115/offline_file_confirm.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(cloud115): 收紧离线确认入口依赖"`

## Verification Matrix

- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_package_r2_contract.py tests/unit/test_cloud115_package_live_exports_pr48.py tests/unit/test_cloud115_package_prefix_live_exports_pr79.py tests/unit/test_cloud115_package_direct_callback_flows_pr203.py tests/unit/test_cloud115_package_direct_persistence_exports_pr225.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_service_r2_contract.py tests/unit/test_cloud115_service_live_exports_pr80.py tests/unit/test_cloud115_service_direct_storage_submodules_pr234.py tests/unit/test_cloud115_service_direct_offline_submit_submodules_pr237.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_file_confirm_r2_contract.py tests/unit/test_cloud115_offline_file_confirm_live_prefix_pr81.py tests/unit/test_cloud115_offline_file_confirm_direct_user_settings_pr137.py`

## Stop Conditions

- 一旦需要修改 `tg_bot/features/cloud115/` 目录下除 3 个权威文件之外的生产文件，立即停止并回到 follow-up design。
- 一旦 `service.py` 的 runtime side-effect 无法在本文件内保留且必须拆出新生产文件，立即停止。
- 一旦实现开始触碰 broad catch、`warn_once`、fallback policy、`services/runtime/*` 或 `tg_bot/app/*`，立即停止。
