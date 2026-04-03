# Solution A Crawler Boundary Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 crawler 域里不属于 boundary 的 broad catch 收口成显式异常或 degraded 结果，让 `services/crawler/usecases.py` 不再裸吞异常。

**Architecture:** 本计划只处理 crawler 域，目标点是 `query_cd2_health(...)` 这类“业务读取 + broad catch”热点。先补 contract，再把 broad catch 改成显式异常映射，最后更新 allowlist 结果。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, pytest, crawler unit tests, contract tests

---

## File Map

- Modify: `services/crawler/usecases.py`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Modify: `tests/unit/test_crawler_usecases.py`
- Modify: `findings.md`
- Modify: `progress.md`

### Task 1: PR-A15 锁定 crawler broad catch 位置

**Files:**
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Modify: `tests/unit/test_crawler_usecases.py`

- [x] **Step 1: 写失败测试，指明 `services/crawler/usecases.py` 不是 allowlist 边界**

```python
def test_crawler_usecases_is_not_boundary_allowlist_target() -> None:
    assert "services/crawler/usecases.py" not in ALLOWED_BOUNDARY_PATHS
```

- [x] **Step 2: 跑定向测试确认现在会红**

Run: `pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/test_crawler_usecases_pr3.py`
Expected: FAIL

- [x] **Step 3: 写最小实现**

```python
from core.exceptions.base import ExternalServiceError


async def query_cd2_health(config_snapshot: dict[str, Any], *, db_health: dict[str, Any]) -> dict[str, Any]:
    try:
        from integrations.cd2_client import Cd2Client, Cd2Config

        ccfg = config_snapshot.get("ccfg")
        cli = Cd2Client(Cd2Config(base_url=str(getattr(ccfg, "deliver_cd2_base_url", "") or "").strip()))
        result = await cli.verify()
        return {"cd2_ok": bool(result.get("ok")) if isinstance(result, dict) else True}
    except (ExternalServiceError, OSError, ValueError) as exc:
        suppress(site="services/crawler/usecases:query_cd2_health", exc=exc, logger=biz, fallback=None)
        return {"cd2_ok": False}
```

只改 `query_cd2_health(...)` 这一处 broad catch，不顺手扫整文件别的逻辑。

- [x] **Step 4: 复跑定向测试**

Run: `pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/test_crawler_usecases_pr3.py`
Expected: PASS

- [x] **Step 5: 提交**

```bash
git add services/crawler/usecases.py tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/test_crawler_usecases_pr3.py
git commit -m "refactor: narrow crawler broad exception handling"
```

### Task 2: PR-A15 同步 boundary 清理记录

**Files:**
- Modify: `findings.md`
- Modify: `progress.md`

- [x] **Step 1: 写失败检查，要求 `PR-A15` 被记录到治理台账**

```python
from pathlib import Path


def test_progress_mentions_pr_a15_boundary_cleanup() -> None:
    text = Path("progress.md").read_text(encoding="utf-8")
    assert "PR-A15" in text
```

- [x] **Step 2: 跑检查确认台账还没更新**

Run: `python - <<'PY'\nfrom pathlib import Path\ntext = Path('progress.md').read_text(encoding='utf-8')\nassert 'PR-A15' in text\nPY`
Expected: FAIL

- [x] **Step 3: 写最小实现**

```markdown
## findings.md
- `PR-A15`: crawler `query_cd2_health(...)` broad catch 已缩成显式异常集合

## progress.md
- `PR-A15`: crawler boundary cleanup 完成，下一步只剩 web_access 域 broad catch
```

- [x] **Step 4: 复跑检查**

Run: `python - <<'PY'\nfrom pathlib import Path\ntext = Path('progress.md').read_text(encoding='utf-8')\nassert 'PR-A15' in text\nPY`
Expected: PASS

- [x] **Step 5: 提交**

```bash
git add findings.md progress.md
git commit -m "docs: record crawler boundary cleanup"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版把 crawler 和 web_access 混成一个 boundary cleanup 计划。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-crawler-boundaries.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。
