# Solution A Web Access Boundary Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `web_access` stealth backend 里非 boundary 的 broad catch 收口掉，避免 `cloak_backend.py` 靠裸 `except Exception` 兜一大片。

**Architecture:** 本计划只处理 `web_access/executors/stealth_backends/cloak_backend.py`。先在 `PR-A3` 已创建的 broad-exception baseline contract 上补 `run(...)` 外层 broad catch 的移除断言，再只改 `run(...)` 这一处 outer broad catch 热点，最后同步删除 baseline 条目与文档台账。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, pytest, web_access unit tests, contract tests
**Execution Environment:** 先在仓库根目录执行 `python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文所有 `python3 -m pytest -q ...` 与 `python3 - <<'PY'` 命令都默认在这个已激活的 Python 3.12 dev 环境里运行，不要直接用系统默认 `python3`。

---

## File Map

- Modify: `web_access/executors/stealth_backends/cloak_backend.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/unit/web_access/test_stealth_backends.py`
- Modify: `findings.md`
- Modify: `progress.md`

**Prerequisite:** `PR-A3` 已先落地 `tests/contract/test_no_broad_exception_outside_boundaries.py` 与 `tools/baselines/broad_exception_paths.txt`。不要在 `PR-A3` 之前执行本计划。

### Task 1: PR-A16 锁定 web_access broad catch 位置

**Files:**
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/unit/web_access/test_stealth_backends.py`

- [ ] **Step 1: 写失败测试，确认 `cloak_backend.py` 已从 broad-exception baseline 删除**

```python
from pathlib import Path


def test_cloak_backend_removed_from_broad_exception_baseline() -> None:
    baseline = Path("tools/baselines/broad_exception_paths.txt").read_text(encoding="utf-8").splitlines()
    assert "web_access/executors/stealth_backends/cloak_backend.py::run" not in baseline
```

- [ ] **Step 2: 跑定向测试确认会红**

Run: `python3 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/web_access/test_stealth_backends.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
from core.exceptions.base import ExternalServiceError


async def run(
    self,
    *,
    request: PageRequest,
    session_ctx: SessionContext,
    policy: AccessPolicy,
) -> StealthRunResult:
    try:
        ...
    except (ExternalServiceError, TimeoutError, OSError, ValueError, RuntimeError) as exc:
        shot = artifact_path("screenshot", self.name, session_ctx.session_key)
        if shot and hasattr(page, "screenshot"):
            try:
                await _maybe_await(page.screenshot(path=shot))
            except (OSError, RuntimeError):
                shot = None
        detail = f"; screenshot={shot}" if shot else ""
        raise RuntimeError(f"CloakBrowser navigation failed{detail}") from exc
```

同时从 `tools/baselines/broad_exception_paths.txt` 删除一行 `web_access/executors/stealth_backends/cloak_backend.py::run`。只把 `run(...)` 这一处 outer broad catch 函数收成显式异常集合，不要改 `ChallengeResolutionState`、`StealthRunResult` 的对外契约。

- [ ] **Step 4: 复跑定向测试**

Run: `python3 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/web_access/test_stealth_backends.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add web_access/executors/stealth_backends/cloak_backend.py tools/baselines/broad_exception_paths.txt tests/unit/web_access/test_stealth_backends.py
git commit -m "refactor: narrow web access broad exception handling"
```

### Task 2: PR-A16 同步台账

**Files:**
- Modify: `findings.md`
- Modify: `progress.md`

- [ ] **Step 1: 写失败检查，要求 `PR-A16` 被写入进度记录**

```python
from pathlib import Path


def test_progress_mentions_pr_a16_boundary_cleanup() -> None:
    progress = Path("progress.md").read_text(encoding="utf-8")
    findings = Path("findings.md").read_text(encoding="utf-8")
    assert "PR-A16" in progress and "web_access boundary cleanup" in progress
    assert "PR-A16" in findings and "cloak_backend.py" in findings
```

- [ ] **Step 2: 跑检查确认记录缺失**

Run: `python3 - <<'PY'\nfrom pathlib import Path\nprogress = Path('progress.md').read_text(encoding='utf-8')\nfindings = Path('findings.md').read_text(encoding='utf-8')\nassert 'PR-A16' in progress and 'web_access boundary cleanup' in progress\nassert 'PR-A16' in findings and 'cloak_backend.py' in findings\nPY`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```markdown
## findings.md
- `PR-A16`: `cloak_backend.py` 非 boundary broad catch 已收口

## progress.md
- `PR-A16`: web_access boundary cleanup 完成，Solution A 的 boundary-only broad catch 基线闭合
```

- [ ] **Step 4: 复跑检查**

Run: `python3 - <<'PY'\nfrom pathlib import Path\nprogress = Path('progress.md').read_text(encoding='utf-8')\nfindings = Path('findings.md').read_text(encoding='utf-8')\nassert 'PR-A16' in progress and 'web_access boundary cleanup' in progress\nassert 'PR-A16' in findings and 'cloak_backend.py' in findings\nPY`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add findings.md progress.md
git commit -m "docs: record web access boundary cleanup"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版把 crawler 和 web_access 混在同一份计划里。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。
- Iteration 3 (`2026-04-03`): Approved，统一补齐 Python 3.12 dev 环境前置与 buildability 约束后，active plan set reviewer 已确认无新的阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-web-access-boundaries.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。
