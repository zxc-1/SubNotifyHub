# Solution A Crawler And WebAccess Boundary Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 crawler / web_access 域里不属于 boundary 的裸 broad exception 收口掉，建立“只有 boundary 层允许 broad catch”的尾段基线。

**Architecture:** 本计划只处理最后一轮 boundary cleanup，不改业务语义。重点是 [services/crawler/usecases.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/usecases.py) 与 [web_access/executors/stealth_backends/cloak_backend.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/web_access/executors/stealth_backends/cloak_backend.py) 中不属于 boundary 的 broad catch，改成显式异常或 shared degraded 语义。执行时配合 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, pytest, web access unit tests, contract tests

---

## File Map

- Modify: `services/crawler/usecases.py`
- Modify: `web_access/executors/stealth_backends/cloak_backend.py`
- Create: `tests/contract/test_boundary_only_broad_exceptions.py`

### Task 1: PR-A15 Boundary-Only Broad Exception Cleanup

**Files:**
- Modify: `services/crawler/usecases.py`
- Modify: `web_access/executors/stealth_backends/cloak_backend.py`
- Create: `tests/contract/test_boundary_only_broad_exceptions.py`
- Test: `tests/unit/web_access/test_stealth_backends.py`

- [ ] **Step 1: 写失败测试，锁定 broad catch 只能留在 boundary 模块**

```python
def test_only_boundary_modules_keep_broad_exception_blocks() -> None:
    offenders = scan_boundary_exceptions()
    assert offenders == []
```

- [ ] **Step 2: 跑定向测试**

Run: `pytest -q tests/contract/test_boundary_only_broad_exceptions.py tests/unit/web_access/test_stealth_backends.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
except (TimeoutError, ExternalServiceError) as exc:
    return build_degraded_result(...)
```

把非 boundary 的裸 `except Exception` 改成显式异常或 degraded 结果，contract 允许的 broad catch 只留在边界文件。

- [ ] **Step 4: 复跑 crawler / web_access 回归**

Run: `pytest -q tests/contract/test_boundary_only_broad_exceptions.py tests/unit/web_access/test_stealth_backends.py tests/unit/test_crawler_usecases.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/crawler/usecases.py web_access/executors/stealth_backends/cloak_backend.py tests/contract/test_boundary_only_broad_exceptions.py
git commit -m "refactor: enforce boundary-only broad exception usage"
```
