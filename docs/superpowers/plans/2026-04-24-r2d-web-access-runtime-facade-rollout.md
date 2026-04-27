# R2D Web Access Runtime Facade Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `web_access/__init__.py` 从“lazy facade 兼 runtime side-effect 入口”收成受控 runtime facade，保留惰性导出语义和现有 API surface，但不再让包根出口变成不可追踪的动态黑盒。

**Architecture:** 这不是 pure barrel 改造，而是 runtime facade 专项。先锁 lazy 语义与 `page_service / asset_service` eager side-effect 现状，再明确 facade truth source、惰性加载边界和允许保留的 runtime owner。必要时可以读取 `web_access/service.py`、`web_access/gateway.py` 作为证据，但主生产写集只允许 `web_access/__init__.py`。

**Tech Stack:** Python 3.12、pytest、web access runtime facade、package root exports

---

## 2026-04-27 核查状态

- 状态：`done`
- 已落实：`web_access/__init__.py` 已作为受控 runtime facade 保留惰性导出语义，并通过 `tests/unit/test_web_access_runtime_facade_r2_contract.py` 锁定允许保留的 lazy/runtime owner 边界；这不是 R2B pure barrel 残留，而是 R2D 的设计目标。
- 未落实：无；`page_service / asset_service` eager side-effect 只作为只读证据保留，没有扩边到 `web_access/service.py` 或 `web_access/gateway.py`。
- 关键证据：`web_access/__init__.py`、`tests/unit/test_web_access_runtime_facade_r2_contract.py`、`tests/unit/crawler/test_runtime_web_access_only.py`

**Parent Spec:** `docs/superpowers/specs/2026-04-23-repo-wide-dynamic-boundary-and-exception-backlog-design.md`

## Scope

- 权威生产写集：
  - `web_access/__init__.py`
- 只读证据文件：
  - `web_access/service.py`
  - `web_access/gateway.py`
  - `web_access/asset_service.py`

## Hard Gates

- 不把本计划伪装成 pure barrel 改造。
- 不修改 `web_access/service.py`、`web_access/gateway.py`、`web_access/asset_service.py` 等子模块实现。
- 不把 `__getattr__` 简单替换成 eager static import；必须保留现有惰性语义，除非另有专门 follow-up design 扩边到 service/gateway。

### Task 1: 锁 `web_access/__init__.py` 的 lazy facade 语义

**Files:**
- Create: `tests/unit/test_web_access_runtime_facade_r2_contract.py`
- Modify: `web_access/__init__.py`
- Modify: `tests/unit/web_access/test_asset_service.py`
- Modify: `tests/unit/web_access/test_gateway.py`
- Modify: `tests/unit/web_access/test_policies.py`
- Modify: `tests/unit/crawler/test_runtime_web_access_only.py`
- Test: `tests/unit/test_web_access_runtime_facade_r2_contract.py`
- Test: `tests/unit/web_access/test_asset_service.py`
- Test: `tests/unit/web_access/test_gateway.py`
- Test: `tests/unit/web_access/test_policies.py`
- Test: `tests/unit/crawler/test_runtime_web_access_only.py`

- [ ] **Step 1: 写失败测试，锁包根导出仍保持 lazy 语义，且不在 import 时立刻实例化 `page_service / asset_service`**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_web_access_runtime_facade_r2_contract.py tests/unit/web_access/test_asset_service.py tests/unit/web_access/test_gateway.py tests/unit/web_access/test_policies.py tests/unit/crawler/test_runtime_web_access_only.py`
- [ ] **Step 3: 写最小实现，只收口 runtime facade truth source**
  - 可以保留受控 lazy lookup seam。
  - 必须显式标明哪些导出允许继续指向 `web_access.service` 的 runtime owner。
  - 若要移除 lazy 语义，必须先开新 follow-up design，下钻 `web_access/service.py` 与 `gateway.py`。
- [ ] **Step 4: 复跑测试并执行 `rg -n "__getattr__|import_module\\(" web_access/__init__.py`**
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(web_access): 收紧运行时 facade 边界"`

## Stop Conditions

- 一旦必须修改 `web_access/service.py`、`web_access/gateway.py`、`web_access/asset_service.py` 才能维持语义，立即停止并回到 follow-up design。
- 一旦执行者试图把本计划按 pure barrel 处理，立即停止。
