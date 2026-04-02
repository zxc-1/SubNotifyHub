# Solution A Broad Exception Guardrail Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在非 boundary 层彻底锁死新增裸 `except Exception`，把 broad catch 留在少数明确的 boundary 文件里。

**Architecture:** 本计划只做 guardrail，不直接改业务逻辑。先在 contract 里实现 AST 扫描，再落白名单路径，最后把 findings/progress 同步成“为什么 boundary 例外仍被允许”。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, ast, pytest contract tests

---

## File Map

- Create: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Modify: `findings.md`
- Modify: `progress.md`

### Task 1: PR-A3 写 broad-exception contract

**Files:**
- Create: `tests/contract/test_no_broad_exception_outside_boundaries.py`

- [ ] **Step 1: 写失败测试，扫描 service / application 主干中的 broad catch**

```python
import ast
from pathlib import Path

SCAN_ROOTS = (
    Path("services"),
    Path("application/usecases"),
)


def _scan_broad_exception_blocks() -> list[str]:
    offenders: list[str] = []
    for root in SCAN_ROOTS:
        for path in root.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler) and node.type is not None and getattr(node.type, "id", "") == "Exception":
                    offenders.append(path.as_posix())
                    break
    return offenders


def test_service_and_usecase_layers_have_no_new_broad_except() -> None:
    assert _scan_broad_exception_blocks() == []
```

- [ ] **Step 2: 跑 contract 确认现在会红**

Run: `pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
ALLOWED_BOUNDARY_PATHS = {
    "core/exceptions/recovery.py",
    "core/logging/best_effort.py",
}


def test_service_and_usecase_layers_have_no_new_broad_except() -> None:
    offenders = [path for path in _scan_broad_exception_blocks() if path not in ALLOWED_BOUNDARY_PATHS]
    assert offenders == []
```

先让 contract 具备“有白名单但默认全拦”的能力，不要一开始就把历史所有例外放进去。

- [ ] **Step 4: 复跑 contract**

Run: `pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: PASS 或只剩明确要在后续 PR 收口的目标文件

- [ ] **Step 5: 提交**

```bash
git add tests/contract/test_no_broad_exception_outside_boundaries.py
git commit -m "test: add broad exception guardrail contract"
```

### Task 2: PR-A3 记录允许例外的 boundary 口径

**Files:**
- Modify: `findings.md`
- Modify: `progress.md`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`

- [ ] **Step 1: 写失败断言，要求白名单路径必须带原因注释**

```python
ALLOWED_BOUNDARY_PATHS = {
    "core/exceptions/recovery.py": "retry/breaker 边界恢复",
    "core/logging/best_effort.py": "best-effort 日志边界",
}


def test_boundary_allowlist_entries_have_human_reason() -> None:
    assert all(reason.strip() for reason in ALLOWED_BOUNDARY_PATHS.values())
```

- [ ] **Step 2: 跑定向测试确认当前没有原因说明**

Run: `pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```markdown
## findings.md
- `PR-A3`: broad-exception guardrail 只允许 `core/exceptions/recovery.py` 与 `core/logging/best_effort.py` 保留 boundary broad catch

## progress.md
- `PR-A3`: 记录 allowlist 的边界理由，后续 `PR-A15 / PR-A16` 继续清 crawler 与 web_access
```

并把 `ALLOWED_BOUNDARY_PATHS` 从纯 set 改成 `dict[path, reason]`，测试里同时校验 path 和 reason。

- [ ] **Step 4: 复跑 contract**

Run: `pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/contract/test_no_broad_exception_outside_boundaries.py findings.md progress.md
git commit -m "docs: record boundary broad-exception allowlist rationale"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版把 broad-exception 护栏和 docs / degraded 混在 foundation 计划里。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-broad-exception-guardrail.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。
