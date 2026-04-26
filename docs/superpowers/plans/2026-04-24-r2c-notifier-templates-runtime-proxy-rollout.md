# R2C Notifier Templates Runtime Proxy Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `notifier/templates/__init__.py` 收口成受控 runtime proxy，保留 `from notifier.templates import renderer` 兼容面，但把 runtime settings、registry 和 builtin renderer 的实时读取路径锁成显式 contract。

**Architecture:** 先锁 runtime proxy contract，再锁 registry / builtin renderer 接线，最后用 notifier pipeline 行为回归确认 compat surface 没被静态导出冻结。该计划不重写 notifier pipeline，只治理模板入口 proxy。

**Tech Stack:** Python 3.12、pytest、notifier registry、template renderer runtime proxy

---

## 2026-04-26 核查状态

- 状态：`done`
- 已落实：`notifier/templates/__init__.py` 已通过 live `registry.register(...)` 补挂 builtin `zh_cn` renderer，`renderer.render(...)` 与 `pipeline_render.render_step()` 在 runtime 替换 registry 或命中缺失 renderer 时都继续沿模板层回退到 builtin。
- 未落实：无；本计划要求的专属 contract 已补齐，runtime proxy 与 pipeline fallback 证据链已落地。
- 关键证据：`notifier/templates/__init__.py`、`tests/unit/test_notifier_templates_package_live_exports_pr78.py`、`tests/unit/test_notifier_templates_runtime_proxy_r2_contract.py`、`tests/unit/test_notifier_pipeline_render_templates_r2_contract.py`
- 处理意见：本计划已收口，后续只需随 notifier 模板入口变更继续复用这些 contract 做回归。

**Parent Spec:** `docs/superpowers/specs/2026-04-23-repo-wide-dynamic-boundary-and-exception-backlog-design.md`

## Scope

- 权威生产写集只包含：
  - `notifier/templates/__init__.py`
- 只读证据文件允许阅读但不自动获得修改授权：
  - `notifier/templates/registry.py`
  - `notifier/templates/zh_cn.py`
  - `notifier/service/pipeline_render.py`

## Hard Gates

- 不把本计划扩成整个 notifier pipeline 重构。
- 不修改 Telegram sender、worker、source parser。
- 不把 runtime proxy 当纯 barrel 处理；必须保留 config-driven renderer fallback 语义。

### Task 1: 锁 `notifier/templates/__init__.py` 的 runtime proxy contract

**Files:**
- Create: `tests/unit/test_notifier_templates_runtime_proxy_r2_contract.py`
- Modify: `notifier/templates/__init__.py`
- Modify: `tests/unit/test_notifier_templates_package_live_exports_pr78.py`
- Test: `tests/unit/test_notifier_templates_runtime_proxy_r2_contract.py`
- Test: `tests/unit/test_notifier_templates_package_live_exports_pr78.py`

- [ ] **Step 1: 写失败测试，锁 runtime settings / registry / builtin renderer 的实时读取关系**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_templates_runtime_proxy_r2_contract.py tests/unit/test_notifier_templates_package_live_exports_pr78.py`
- [ ] **Step 3: 写最小实现**
  - `default_registry` 与 `register` 继续实时跟随 registry truth source。
  - `renderer.render(...)` 继续按 runtime settings 选 renderer，不得冻结为 static import。
- [ ] **Step 4: 复跑测试并静态确认**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_templates_runtime_proxy_r2_contract.py tests/unit/test_notifier_templates_package_live_exports_pr78.py`
  - Run: `! rg -n "from settings.runtime import get_settings|from \\. import zh_cn|from \\.registry import default_registry, register" notifier/templates/__init__.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(notifier): 收紧模板运行时代理层"`

### Task 2: 锁 builtin renderer 注册路径与缺失 renderer fallback 语义

**Files:**
- Create: `tests/unit/test_notifier_pipeline_render_templates_r2_contract.py`
- Modify: `notifier/templates/__init__.py`
- Modify: `tests/unit/test_notifier_templates_package_live_exports_pr78.py`
- Test: `tests/unit/test_notifier_pipeline_render_templates_r2_contract.py`
- Test: `tests/unit/test_notifier_templates_package_live_exports_pr78.py`

- [ ] **Step 1: 先扩失败测试，锁 `pipeline_render.render_step()` 经过 `renderer.render(...)` 的真实模板调用链，以及 builtin renderer fallback 不被静态冻结**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_pipeline_render_templates_r2_contract.py tests/unit/test_notifier_templates_package_live_exports_pr78.py`
- [ ] **Step 3: 写最小实现**
  - 缺失 renderer 时继续回退 builtin renderer。
  - 不重写 registry 设计；只明确注册时机、读取路径与 `pipeline_render` 通过模板层取文案的真实链路。
- [ ] **Step 4: 复跑测试**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_templates_runtime_proxy_r2_contract.py tests/unit/test_notifier_pipeline_render_templates_r2_contract.py tests/unit/test_notifier_templates_package_live_exports_pr78.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(notifier): 锁定模板注册与回退语义"`

## Verification Matrix

- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_templates_runtime_proxy_r2_contract.py tests/unit/test_notifier_templates_package_live_exports_pr78.py tests/unit/test_notifier_pipeline_render_templates_r2_contract.py`

## Stop Conditions

- 一旦需要修改 `notifier/telegram/*`、`notifier/service/pipeline_render.py` 之外的大量非模板 owner，立即停止。
- 一旦为了去动态代理而破坏 config-driven renderer fallback，立即停止。
