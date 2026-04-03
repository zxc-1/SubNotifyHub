# Solution A Broad Exception Guardrail Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在非 boundary 层彻底锁死新增裸 `except Exception`，把 broad catch 留在少数明确的 boundary 文件里。

**Architecture:** 本计划只做 guardrail，不直接改业务逻辑。先在 contract 里实现 AST 扫描，并把当前 `services / application/usecases / web_access/executors` 的 broad-exception 热点固化成 committed baseline，再补 boundary / follow-up cleanup 的原因口径，最后把 findings/progress 同步成“为什么 `PR-A15 / PR-A16` 仍要继续删 baseline 条目”。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, ast, pytest contract tests
**Execution Environment:** 先在仓库根目录执行 `python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文所有 `python3 -m pytest -q ...` 与 `python3 - <<'PY'` 命令都默认在这个已激活的 Python 3.12 dev 环境里运行，不要直接用系统默认 `python3`。

---

## File Map

- Create: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Create: `tools/baselines/broad_exception_paths.txt`
- Modify: `findings.md`
- Modify: `progress.md`

### Task 1: PR-A3 写 broad-exception baseline contract

**Files:**
- Create: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Create: `tools/baselines/broad_exception_paths.txt`

- [ ] **Step 1: 写失败测试，锁定 broad-exception 扫描结果必须与已提交 baseline 一致**

```python
import ast
from pathlib import Path

BASELINE_PATH = Path("tools/baselines/broad_exception_paths.txt")

SCAN_ROOTS = (
    Path("services"),
    Path("application/usecases"),
    Path("web_access/executors"),
)


def _owner_name(parents: dict[ast.AST, ast.AST], node: ast.AST) -> str:
    current = node
    while current in parents:
        current = parents[current]
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return current.name
    return "<module>"


def _scan_broad_exception_blocks() -> list[str]:
    offenders: list[str] = []
    for root in SCAN_ROOTS:
        for path in root.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            parents: dict[ast.AST, ast.AST] = {}
            for parent in ast.walk(tree):
                for child in ast.iter_child_nodes(parent):
                    parents[child] = parent
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler) and node.type is not None and getattr(node.type, "id", "") == "Exception":
                    offenders.append(f"{path.as_posix()}::{_owner_name(parents, node)}")
    return sorted(set(offenders))


def _load_baseline() -> list[str]:
    if not BASELINE_PATH.exists():
        return []
    return [line.strip() for line in BASELINE_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_broad_exception_scan_matches_committed_baseline() -> None:
    assert _scan_broad_exception_blocks() == _load_baseline()
```

- [ ] **Step 2: 跑 contract 确认现在会红**

Run: `python3 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: FAIL，当前 baseline 文件尚不存在

- [ ] **Step 3: 写最小实现**

```bash
python3 - <<'PY' > tools/baselines/broad_exception_paths.txt
import ast
from pathlib import Path

roots = (
    Path("services"),
    Path("application/usecases"),
    Path("web_access/executors"),
)
offenders = []
for root in roots:
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parents[child] = parent
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is not None and getattr(node.type, "id", "") == "Exception":
                current = node
                owner = "<module>"
                while current in parents:
                    current = parents[current]
                    if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        owner = current.name
                        break
                offenders.append(f"{path.as_posix()}::{owner}")
print("\n".join(sorted(set(offenders))))
PY
```

把生成出来的 baseline 文件一并提交，让 contract 先具备“扫描结果必须和仓库已知 broad-exception 热点完全一致”的能力；baseline 统一按 `path::function` 记账，后续 `PR-A15 / PR-A16` 就通过删自己负责的热点函数条目来证明 broad catch 已被真正收口。

- [ ] **Step 4: 复跑 contract**

Run: `python3 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/contract/test_no_broad_exception_outside_boundaries.py tools/baselines/broad_exception_paths.txt
git commit -m "test: add broad exception guardrail contract"
```

### Task 2: PR-A3 记录 broad-exception baseline 的边界 / 跟进口径

**Files:**
- Modify: `findings.md`
- Modify: `progress.md`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`

- [ ] **Step 1: 写失败断言，要求关键 tracked 路径必须带 human reason**

```python
TRACKED_PATH_REASONS = {
    "services/crawler/usecases.py::query_cd2_health": "",
    "web_access/executors/stealth_backends/cloak_backend.py::run": "",
}


def test_tracked_broad_exception_paths_have_human_reason() -> None:
    assert all(reason.strip() for reason in TRACKED_PATH_REASONS.values())
```

- [ ] **Step 2: 跑定向测试确认当前 reason 仍为空**

Run: `python3 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```markdown
## findings.md
- `PR-A3`: broad-exception guardrail 先把 `services / application/usecases / web_access/executors` 的现存 broad catch 固化成 committed baseline，后续 `PR-A15 / PR-A16` 继续删 crawler / web_access 条目
- `PR-A3`: `core/exceptions/recovery.py` 与 `core/logging/best_effort.py` 仍是 shared degraded / best-effort boundary，但当前 contract 扫描范围只覆盖 `services / application/usecases / web_access/executors`
- `PR-A3`: baseline 里的 `services/crawler/usecases.py::query_cd2_health` 与 `web_access/executors/stealth_backends/cloak_backend.py::run` 是明确待清理热点，分别由 `PR-A15 / PR-A16` 删除

## progress.md
- `PR-A3`: broad-exception baseline 已建立，后续每个 cleanup PR 都必须同步删除对应 baseline 条目
```

并把 `TRACKED_PATH_REASONS` 的 2 个 value 分别补成：
- `services/crawler/usecases.py::query_cd2_health`: `PR-A15 待清理 broad catch 热点`
- `web_access/executors/stealth_backends/cloak_backend.py::run`: `PR-A16 待清理 broad catch 热点`

- [ ] **Step 4: 复跑 contract**

Run: `python3 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/contract/test_no_broad_exception_outside_boundaries.py findings.md progress.md
git commit -m "docs: record broad-exception baseline rationale"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版把 broad-exception 护栏和 docs / degraded 混在 foundation 计划里。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。
- Iteration 3 (`2026-04-03`): Approved，统一补齐 Python 3.12 dev 环境前置与 buildability 约束后，active plan set reviewer 已确认无新的阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-broad-exception-guardrail.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。
