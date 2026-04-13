# Test Asset Rationalization Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把已经开始膨胀成热点的超长 contract / unit 测试文件拆成更清晰的主题文件和 helper，降低阅读与维护成本，同时不改变测试收集结果和 contract 语义。

**Architecture:** 这份计划只治理测试资产，不碰生产逻辑。做法是先锁 `collect-only` 和关键 contract 不变量，再把公共 builder/assert helper 下沉到 `tests/helpers`，最后逐个拆超长测试文件，优先处理 logging / bizlog / share-resolver 几个最胖的文件。

**Tech Stack:** Python 3.12、pytest、repo-local modularity guardrails、Markdown-free test refactor

---

**Parent Spec:** `docs/superpowers/specs/2026-04-13-governance-remediation-spec.md`

## File Map

- Create: `tests/helpers/log_assertions.py`
- Create: `tests/helpers/share_resolver_builders.py`
- Create: `tests/unit/test_test_asset_collect_stability.py`
- Modify: `tests/contract/test_bizlog_properties.py`
- Modify: `tests/contract/test_structured_log_properties.py`
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Modify: `tests/unit/share_resolver_hotspots_pr16_decision_finalize.py`
- Modify: `tests/unit/test_crawler_admin_handlers_pr10.py`

### Task 1: 先锁 collect 稳定和 helper 下沉边界

**Files:**
- Create: `tests/unit/test_test_asset_collect_stability.py`
- Create: `tests/helpers/log_assertions.py`
- Create: `tests/helpers/share_resolver_builders.py`
- Test: `tests/unit/test_test_asset_collect_stability.py`

- [ ] **Step 1: 写失败测试，锁 helper 模块存在且 collect 数量稳定**

```python
def test_test_helpers_modules_exist() -> None:
    assert Path("tests/helpers/log_assertions.py").exists()
    assert Path("tests/helpers/share_resolver_builders.py").exists()
```

- [ ] **Step 2: 跑测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_test_asset_collect_stability.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，新增 helper 文件**

要求：
- 先只搬公共断言和 builder，不改测试语义

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_test_asset_collect_stability.py
PYTHONPATH=. .venv/bin/python3.12 -m pytest --collect-only -q
```

Expected:
- PASS
- collect 结果稳定

- [ ] **Step 5: 提交**

```bash
git add tests/helpers/log_assertions.py tests/helpers/share_resolver_builders.py tests/unit/test_test_asset_collect_stability.py
git commit -m "test(helpers): 抽取公共测试辅助模块"
```

### Task 2: 拆 logging / bizlog contract 大文件

**Files:**
- Modify: `tests/contract/test_bizlog_properties.py`
- Modify: `tests/contract/test_structured_log_properties.py`
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Modify: `tests/helpers/log_assertions.py`
- Test: `tests/contract/test_bizlog_properties.py`
- Test: `tests/contract/test_structured_log_properties.py`

- [ ] **Step 1: 写失败测试，锁 helper 已被使用**

```python
from pathlib import Path


def test_logging_contracts_use_shared_assertion_helpers() -> None:
    assert "tests.helpers.log_assertions" in Path("tests/contract/test_bizlog_properties.py").read_text(encoding="utf-8")
```

- [ ] **Step 2: 跑测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_bizlog_properties.py \
  tests/contract/test_structured_log_properties.py
```

Expected:
- FAIL 或至少当前文件仍未使用 helper

- [ ] **Step 3: 写最小实现，抽公共断言与 fixture builder**

要求：
- 把重复日志断言、color/format 校验、expected field builder 下沉到 helper
- 超长文件拆成主题 section 或新 sibling 文件，但不改变 contract surface

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_bizlog_properties.py \
  tests/contract/test_structured_log_properties.py \
  tests/contract/test_logging_color_properties.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add tests/contract/test_bizlog_properties.py tests/contract/test_structured_log_properties.py tests/contract/test_engineering_guardrails_rollout_contract.py tests/helpers/log_assertions.py
git commit -m "test(logging): 拆分超长日志 contract 资产"
```

### Task 3: 拆 share-resolver / crawler admin 的超长 unit 文件

**Files:**
- Modify: `tests/unit/share_resolver_hotspots_pr16_decision_finalize.py`
- Modify: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Modify: `tests/helpers/share_resolver_builders.py`
- Test: `tests/unit/share_resolver_hotspots_pr16_decision_finalize.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10.py`

- [ ] **Step 1: 写失败测试，锁两个热点测试文件开始消费 helper**

```python
from pathlib import Path


def test_share_resolver_hotspot_test_uses_helper_builder() -> None:
    assert "tests.helpers.share_resolver_builders" in Path("tests/unit/share_resolver_hotspots_pr16_decision_finalize.py").read_text(encoding="utf-8")
```

- [ ] **Step 2: 跑测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/share_resolver_hotspots_pr16_decision_finalize.py \
  tests/unit/test_crawler_admin_handlers_pr10.py
```

Expected:
- FAIL 或者当前文件仍无 helper 消费点

- [ ] **Step 3: 写最小实现，抽 builder / fixture / repeated assertion**

要求：
- 不改变已有测试 ID 和行为断言
- 优先搬重复 builder、sys.modules 伪模块装配、场景基线数据

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/share_resolver_hotspots_pr16_decision_finalize.py \
  tests/unit/test_crawler_admin_handlers_pr10.py \
  tests/unit/test_share_resolver_hotspots_pr16.py \
  tests/unit/test_crawler_usecases_pr3.py
PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths \
  tests/contract/test_bizlog_properties.py \
  tests/contract/test_structured_log_properties.py \
  tests/unit/share_resolver_hotspots_pr16_decision_finalize.py \
  tests/unit/test_crawler_admin_handlers_pr10.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add tests/unit/share_resolver_hotspots_pr16_decision_finalize.py tests/unit/test_crawler_admin_handlers_pr10.py tests/helpers/share_resolver_builders.py
git commit -m "test(hotspots): 瘦身超长测试资产"
```
