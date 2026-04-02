# Compatibility Debt PR-D Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 先后收口 `CD-006` 与 `CD-005` 的内部断旧路：先把仓库内部对 `notifier` 顶层 shim 的依赖切到 canonical 入口，再把 `core.logging_setup / core.bizlogger_adapter / core.env_store` 正式纳入 deprecated import guardrail。

**Architecture:** 不删除 `notifier/*` 与 `core/*` 这些 shim / re-export 文件；只做四件事：一是扩展 [tests/contract/test_no_deprecated_imports.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_no_deprecated_imports.py)，把 `notifier` 顶层 shim 与 `core.logging_setup / core.bizlogger_adapter / core.env_store` 都纳入黑名单；二是把内部主干导入改到 [domain/models.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/domain/models.py) 与 [notifier/service/process.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/service/process.py)；三是把 deprecated import 检测升级为只识别真实 import，避免被 docstring / 迁移示例误伤；四是回填兼容债台账与证据文档，明确“shim 继续保留，但只给外部兼容留口子”。

**Tech Stack:** Python 3.12, pytest, ruff, notifier pipeline, governance docs

---

### Task 1: 先补失败的 contract

**Files:**
- Modify: `tests/contract/test_no_deprecated_imports.py`

- [ ] **Step 1: 把 `notifier` 顶层 shim 导入加进 deprecated import 黑名单**

目标：

- 禁止主干继续导入：
  - `notifier.config`
  - `notifier.models`
  - `notifier.services`
  - `notifier.security`

- [ ] **Step 2: 跑 contract 确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_no_deprecated_imports.py -k deprecated_imports
```

Expected: FAIL，失败点集中在仓库内部仍在引用 `notifier.models` / `notifier.services`

### Task 2: 做最小实现

**Files:**
- Modify: `api/debug.py`
- Modify: `bootstrap/bootstrap_wiring.py`
- Modify: `crawler/notify.py`
- Modify: `notifier/service/*.py`
- Modify: `notifier/templates/registry.py`
- Modify: `notifier/worker.py`
- Modify: `notifier/telegram/flow_types.py`
- Modify: `notifier/mediahelp/*.py`
- Modify: `services/dedup/services/notifier.py`
- Modify: `tests/unit/test_notifier_helpers_pr6.py`

- [ ] **Step 1: 把 `notifier.models` 统一切到 `domain.models`**

要求：

- 只改 import，不顺手改行为逻辑。
- 以 `domain.models` 作为唯一 canonical 模型入口。

- [ ] **Step 2: 把 `notifier.services` 统一切到 `notifier.service.process`**

要求：

- 只保留 shim 文件对外兼容职责。
- 主干内部不再通过 `notifier.services` 访问处理链。

### Task 3: 回填文档与验证

**Files:**
- Modify: `docs/compatibility-debt-evidence-pr-a.md`
- Modify: `docs/compatibility-debt-ledger.md`

- [ ] **Step 1: 回填 `CD-006` 的 PR-D 落地事实**

至少写清：

- `PR-D` 已将仓库内部 `notifier.models` / `notifier.services` 导入切到 canonical 入口
- `tests/contract/test_no_deprecated_imports.py` 已新增 notifier shim 黑名单，防止回流

- [ ] **Step 1.5: 回填 `CD-005` 的 PR-D 第二刀事实**

至少写清：

- `tests/contract/test_no_deprecated_imports.py` 已新增 `core.logging_setup / core.bizlogger_adapter / core.env_store` 黑名单
- deprecated import 检测已改成基于 AST，只识别真实 import，不再误伤迁移示例文本

- [ ] **Step 2: 跑 PR-D 最小验证集合**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_no_deprecated_imports.py \
  tests/contract/test_submodule_api_properties.py \
  tests/unit/test_notifier_helpers_pr6.py \
  tests/unit/test_notifier_pipeline_pr6.py
```

- [ ] **Step 3: 对改动文件跑定向 ruff**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  api/debug.py \
  bootstrap/bootstrap_wiring.py \
  crawler/notify.py \
  domain/models.py \
  notifier/service \
  notifier/templates/registry.py \
  notifier/worker.py \
  notifier/telegram/flow_types.py \
  notifier/mediahelp \
  services/dedup/services/notifier.py \
  tests/contract/test_no_deprecated_imports.py \
  tests/contract/test_submodule_api_properties.py \
  tests/unit/test_notifier_helpers_pr6.py
```
