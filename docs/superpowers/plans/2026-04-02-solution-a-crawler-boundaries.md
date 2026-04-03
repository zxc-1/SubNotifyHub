# Solution A Crawler Boundary Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 crawler 域里不属于 boundary 的 broad catch 收口成显式异常或 degraded 结果，让 `services/crawler/usecases.py` 不再裸吞异常。

**Architecture:** 本计划只处理 crawler 域，目标点是 `query_cd2_health(...)` 这类“业务读取 + broad catch”热点。先在 `PR-A3` 已创建的 broad-exception baseline contract 上补 crawler 移除断言，再把 broad catch 改成显式异常映射，最后同步删除 baseline 条目。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, pytest, crawler unit tests, contract tests
**Execution Environment:** 先在仓库根目录执行 `python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文所有 `python3 -m pytest -q ...` 与 `python3 - <<'PY'` 命令都默认在这个已激活的 Python 3.12 dev 环境里运行，不要直接用系统默认 `python3`。

---

## File Map

- Modify: `services/crawler/usecases.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/unit/test_crawler_usecases_pr3.py`
- Modify: `findings.md`
- Modify: `progress.md`

**Prerequisite:** `PR-A3` 已先落地 `tests/contract/test_no_broad_exception_outside_boundaries.py` 与 `tools/baselines/broad_exception_paths.txt`。不要在 `PR-A3` 之前执行本计划。

### Task 1: PR-A15 锁定 crawler broad catch 位置

**Files:**
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/unit/test_crawler_usecases_pr3.py`

- [ ] **Step 1: 写失败测试，锁定 crawler broad catch 条目必须从 baseline 里删掉**

```python
from pathlib import Path


def test_crawler_usecases_removed_from_broad_exception_baseline() -> None:
    baseline = Path("tools/baselines/broad_exception_paths.txt").read_text(encoding="utf-8").splitlines()
    assert "services/crawler/usecases.py::query_cd2_health" not in baseline
```

- [ ] **Step 2: 跑定向测试确认现在会红**

Run: `python3 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/test_crawler_usecases_pr3.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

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

同时从 `tools/baselines/broad_exception_paths.txt` 删除一行 `services/crawler/usecases.py::query_cd2_health`。只改 `query_cd2_health(...)` 这一处 broad catch，不顺手扫整文件别的逻辑。

- [ ] **Step 4: 复跑定向测试**

Run: `python3 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/test_crawler_usecases_pr3.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/crawler/usecases.py tools/baselines/broad_exception_paths.txt tests/unit/test_crawler_usecases_pr3.py
git commit -m "refactor: narrow crawler broad exception handling"
```

### Task 2: PR-A15 同步 boundary 清理记录

**Files:**
- Modify: `findings.md`
- Modify: `progress.md`

- [ ] **Step 1: 写失败检查，要求 `PR-A15` 被记录到治理台账**

```python
from pathlib import Path


def test_progress_mentions_pr_a15_boundary_cleanup() -> None:
    progress = Path("progress.md").read_text(encoding="utf-8")
    findings = Path("findings.md").read_text(encoding="utf-8")
    assert "PR-A15" in progress and "crawler boundary cleanup" in progress
    assert "PR-A15" in findings and "query_cd2_health" in findings
```

- [ ] **Step 2: 跑检查确认台账还没更新**

Run: `python3 - <<'PY'\nfrom pathlib import Path\nprogress = Path('progress.md').read_text(encoding='utf-8')\nfindings = Path('findings.md').read_text(encoding='utf-8')\nassert 'PR-A15' in progress and 'crawler boundary cleanup' in progress\nassert 'PR-A15' in findings and 'query_cd2_health' in findings\nPY`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```markdown
## findings.md
- `PR-A15`: crawler `query_cd2_health(...)` broad catch 已缩成显式异常集合

## progress.md
- `PR-A15`: crawler boundary cleanup 完成，下一步只剩 web_access 域 broad catch
```

- [ ] **Step 4: 复跑检查**

Run: `python3 - <<'PY'\nfrom pathlib import Path\nprogress = Path('progress.md').read_text(encoding='utf-8')\nfindings = Path('findings.md').read_text(encoding='utf-8')\nassert 'PR-A15' in progress and 'crawler boundary cleanup' in progress\nassert 'PR-A15' in findings and 'query_cd2_health' in findings\nPY`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add findings.md progress.md
git commit -m "docs: record crawler boundary cleanup"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版把 crawler 和 web_access 混成一个 boundary cleanup 计划。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。
- Iteration 3 (`2026-04-03`): Approved，统一补齐 Python 3.12 dev 环境前置与 buildability 约束后，active plan set reviewer 已确认无新的阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-crawler-boundaries.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。
