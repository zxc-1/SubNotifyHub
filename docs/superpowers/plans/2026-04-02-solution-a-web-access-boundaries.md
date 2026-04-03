# Solution A Web Access Boundary Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `web_access` stealth backend 里非 boundary 的 broad catch 收口掉，避免 `cloak_backend.py` 靠裸 `except Exception` 兜一大片。

**Architecture:** 本计划只处理 `web_access/executors/stealth_backends/cloak_backend.py`。先补 contract，再只改 `_maybe_handle_adult_gate(...)` / `run(...)` 这类非 boundary broad catch 热点，最后同步文档台账。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, pytest, web_access unit tests, contract tests

---

## File Map

- Modify: `web_access/executors/stealth_backends/cloak_backend.py`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Modify: `tests/unit/web_access/test_stealth_backends.py`
- Modify: `findings.md`
- Modify: `progress.md`

### Task 1: PR-A16 锁定 web_access broad catch 位置

**Files:**
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Modify: `tests/unit/web_access/test_stealth_backends.py`

- [x] **Step 1: 写失败测试，确认 `cloak_backend.py` 不属于 broad-catch allowlist**

```python
def test_cloak_backend_is_not_boundary_allowlist_target() -> None:
    assert "web_access/executors/stealth_backends/cloak_backend.py" not in ALLOWED_BOUNDARY_PATHS
```

- [x] **Step 2: 跑定向测试确认会红**

Run: `pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/web_access/test_cloak_backend_pr3.py`
Expected: FAIL

- [x] **Step 3: 写最小实现**

```python
from core.exceptions.base import ExternalServiceError


async def _maybe_handle_adult_gate(
    self,
    *,
    page: Any,
    request: PageRequest,
    policy: AccessPolicy,
    html: str | None,
    text: str | None,
    title: str | None,
) -> tuple[str | None, str | None, str | None, bool, bool, str | None]:
    adult_gate_detected = looks_like_adult_gate_payload(html=html, text=text, title=title)
    if not adult_gate_detected:
        return html, text, title, False, False, None
    try:
        adult_gate_passed, adult_gate_selector = await self._maybe_pass_adult_gate(
            page,
            timeout_ms=self._challenge_timeout_ms(request, policy),
        )
    except (ExternalServiceError, TimeoutError, ValueError) as exc:
        biz.warn_once(
            "⚠️ adult gate 处理已降级：验证页处理失败，已返回未通过状态。",
            key="web_access:adult_gate_degraded",
            site="cloak_backend._maybe_handle_adult_gate",
            reason=type(exc).__name__,
        )
        return html, text, title, True, False, None
    if adult_gate_passed:
        html, text, title = await self._read_page_payload(page, timeout_ms=self._challenge_timeout_ms(request, policy))
    return html, text, title, True, adult_gate_passed, adult_gate_selector
```

只把非 boundary broad catch 缩成显式异常集合，不要改 `ChallengeResolutionState`、`StealthRunResult` 的对外契约。

- [x] **Step 4: 复跑定向测试**

Run: `pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/web_access/test_cloak_backend_pr3.py`
Expected: PASS

- [x] **Step 5: 提交**

```bash
git add web_access/executors/stealth_backends/cloak_backend.py tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/web_access/test_cloak_backend_pr3.py
git commit -m "refactor: narrow web access broad exception handling"
```

### Task 2: PR-A16 同步台账

**Files:**
- Modify: `findings.md`
- Modify: `progress.md`

- [x] **Step 1: 写失败检查，要求 `PR-A16` 被写入进度记录**

```python
from pathlib import Path


def test_progress_mentions_pr_a16_boundary_cleanup() -> None:
    text = Path("progress.md").read_text(encoding="utf-8")
    assert "PR-A16" in text
```

- [x] **Step 2: 跑检查确认记录缺失**

Run: `python - <<'PY'\nfrom pathlib import Path\ntext = Path('progress.md').read_text(encoding='utf-8')\nassert 'PR-A16' in text\nPY`
Expected: FAIL

- [x] **Step 3: 写最小实现**

```markdown
## findings.md
- `PR-A16`: `cloak_backend.py` 非 boundary broad catch 已收口

## progress.md
- `PR-A16`: web_access boundary cleanup 完成，Solution A 的 boundary-only broad catch 基线闭合
```

- [x] **Step 4: 复跑检查**

Run: `python - <<'PY'\nfrom pathlib import Path\ntext = Path('progress.md').read_text(encoding='utf-8')\nassert 'PR-A16' in text\nPY`
Expected: PASS

- [x] **Step 5: 提交**

```bash
git add findings.md progress.md
git commit -m "docs: record web access boundary cleanup"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版把 crawler 和 web_access 混在同一份计划里。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-web-access-boundaries.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。
