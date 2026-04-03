# Solution A Shared Degraded Semantics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给 shared exception / recovery / logging 基础设施补统一的 degraded 语义，避免各域继续手搓“吞异常后继续执行”的半成品。

**Architecture:** 本计划只处理 `core/exceptions` 与 `core/logging`。先在 `base.py` 定义标准降级上下文对象，再在 `recovery.py` 提供构造 helper，最后把 `best_effort_log` 接到统一字段口径上。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, dataclasses, pytest, structured bizlog
**Execution Environment:** 先在仓库根目录执行 `python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文所有 `python3 -m pytest -q ...` 与 `python3 - <<'PY'` 命令都默认在这个已激活的 Python 3.12 dev 环境里运行，不要直接用系统默认 `python3`。

---

## File Map

- Modify: `core/exceptions/base.py`
- Modify: `core/exceptions/recovery.py`
- Modify: `core/logging/best_effort.py`
- Create: `tests/unit/test_degraded_result_logging.py`
- Modify: `findings.md`
- Modify: `progress.md`

### Task 1: PR-A2 定义 DegradedContext

**Files:**
- Modify: `core/exceptions/base.py`
- Create: `tests/unit/test_degraded_result_logging.py`

- [ ] **Step 1: 写失败测试，锁定 degraded context 的标准字段**

```python
from core.exceptions.base import DegradedContext


def test_degraded_context_exposes_standard_fields() -> None:
    ctx = DegradedContext(
        source="dashboard_emby_recent",
        reason="http_timeout",
        recovered_by="best_effort_log",
        impact_scope="dashboard",
    )
    assert ctx.source == "dashboard_emby_recent"
    assert ctx.reason == "http_timeout"
    assert ctx.recovered_by == "best_effort_log"
    assert ctx.impact_scope == "dashboard"
```

- [ ] **Step 2: 跑定向测试确认会红**

Run: `python3 -m pytest -q tests/unit/test_degraded_result_logging.py`
Expected: FAIL，`DegradedContext` 尚不存在

- [ ] **Step 3: 写最小实现**

```python
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DegradedContext:
    source: str
    reason: str
    recovered_by: str
    impact_scope: str
    detail: str = ""
```

把这段定义加到 `core/exceptions/base.py`，放在 `ExternalServiceError` 后面，作为 shared degraded payload。

- [ ] **Step 4: 复跑定向测试**

Run: `python3 -m pytest -q tests/unit/test_degraded_result_logging.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add core/exceptions/base.py tests/unit/test_degraded_result_logging.py
git commit -m "refactor: add shared degraded context type"
```

### Task 2: PR-A2 在 recovery 层补统一构造 helper

**Files:**
- Modify: `core/exceptions/recovery.py`
- Modify: `tests/unit/test_degraded_result_logging.py`

- [ ] **Step 1: 写失败测试，锁定 recovery 层暴露 degraded helper**

```python
from core.exceptions.recovery import build_degraded_context


def test_build_degraded_context_sets_recovered_by_and_scope() -> None:
    ctx = build_degraded_context(
        source="settings_reload",
        reason="validation_error",
        recovered_by="reload_settings",
        impact_scope="settings",
    )
    assert ctx.recovered_by == "reload_settings"
    assert ctx.impact_scope == "settings"
```

- [ ] **Step 2: 跑定向测试确认 helper 不存在**

Run: `python3 -m pytest -q tests/unit/test_degraded_result_logging.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
from core.exceptions.base import DegradedContext


def build_degraded_context(
    *,
    source: str,
    reason: str,
    recovered_by: str,
    impact_scope: str,
    detail: str = "",
) -> DegradedContext:
    return DegradedContext(
        source=source,
        reason=reason,
        recovered_by=recovered_by,
        impact_scope=impact_scope,
        detail=detail,
    )
```

把 helper 放到 `CircuitBreakerOpenError` 之后、`with_retry(...)` 之前，避免新 helper 又被塞回业务模块里。

- [ ] **Step 4: 复跑定向测试**

Run: `python3 -m pytest -q tests/unit/test_degraded_result_logging.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add core/exceptions/recovery.py tests/unit/test_degraded_result_logging.py
git commit -m "refactor: add degraded context builder"
```

### Task 3: PR-A2 把 best_effort_log 接到统一 degraded 字段

**Files:**
- Modify: `core/logging/best_effort.py`
- Modify: `tests/unit/test_degraded_result_logging.py`

- [ ] **Step 1: 写失败测试，锁定 best_effort_log 会输出 degraded 字段**

```python
from dataclasses import asdict

from core.exceptions.recovery import build_degraded_context
from core.logging.best_effort import best_effort_log


def test_best_effort_log_emits_degraded_fields(caplog, fake_biz_logger) -> None:
    ctx = build_degraded_context(
        source="dashboard_emby_recent",
        reason="http_timeout",
        recovered_by="load_dashboard_service_context",
        impact_scope="dashboard",
    )
    best_effort_log(fake_biz_logger, "获取 Emby recent 失败（已降级）", extra={"degraded": asdict(ctx)}, exc_info=False)
    assert "dashboard_emby_recent" in caplog.text
    assert "http_timeout" in caplog.text
```

- [ ] **Step 2: 跑定向测试确认现有日志字段不完整**

Run: `python3 -m pytest -q tests/unit/test_degraded_result_logging.py tests/contract/test_structured_log_properties.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
def best_effort_log(
    logger: BizLoggerAdapter,
    message: str,
    *,
    throttle_key: Optional[str] = None,
    throttle_seconds: int = 60,
    extra: Optional[Mapping[str, Any]] = None,
    exc_info: bool = True,
) -> None:
    kv = dict(extra or {})
    degraded = kv.pop("degraded", None)
    if degraded:
        kv.setdefault("degraded_source", degraded.get("source"))
        kv.setdefault("degraded_reason", degraded.get("reason"))
        kv.setdefault("degraded_recovered_by", degraded.get("recovered_by"))
        kv.setdefault("degraded_scope", degraded.get("impact_scope"))
```

保留 `trace_id / req_path / req_method` 的现有默认字段，不要改现有 throttling 行为。

- [ ] **Step 4: 复跑共享基础设施回归**

Run: `python3 -m pytest -q tests/unit/test_degraded_result_logging.py tests/contract/test_structured_log_properties.py tests/contract/test_warn_fail_has_next_steps.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add core/logging/best_effort.py tests/unit/test_degraded_result_logging.py
git commit -m "refactor: unify degraded fields in best effort logging"
```

### Task 4: PR-A2 同步 degraded 语义治理台账

**Files:**
- Modify: `findings.md`
- Modify: `progress.md`

- [ ] **Step 1: 写失败检查，要求 `PR-A2` degraded 语义被记录进台账**

```python
from pathlib import Path


def test_progress_mentions_pr_a2_shared_degraded_semantics() -> None:
    progress = Path("progress.md").read_text(encoding="utf-8")
    findings = Path("findings.md").read_text(encoding="utf-8")
    assert "PR-A2" in progress and "shared degraded semantics" in progress
    assert "PR-A2" in findings and "DegradedContext" in findings
```

- [ ] **Step 2: 跑检查确认台账还没同步**

Run: `python3 - <<'PY'\nfrom pathlib import Path\nprogress = Path('progress.md').read_text(encoding='utf-8')\nfindings = Path('findings.md').read_text(encoding='utf-8')\nassert 'PR-A2' in progress and 'shared degraded semantics' in progress\nassert 'PR-A2' in findings and 'DegradedContext' in findings\nPY`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```markdown
## findings.md
- `PR-A2`: `DegradedContext / build_degraded_context / best_effort_log` 已统一 shared degraded 字段口径，fallback 语义不再散落在业务层各自手搓

## progress.md
- `PR-A2`: shared degraded semantics 已集中到 `core/exceptions` 与 `core/logging`，后续各域只复用统一 degraded payload / helper / logging 字段
```

- [ ] **Step 4: 复跑检查**

Run: `python3 - <<'PY'\nfrom pathlib import Path\nprogress = Path('progress.md').read_text(encoding='utf-8')\nfindings = Path('findings.md').read_text(encoding='utf-8')\nassert 'PR-A2' in progress and 'shared degraded semantics' in progress\nassert 'PR-A2' in findings and 'DegradedContext' in findings\nPY`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add findings.md progress.md
git commit -m "docs: record shared degraded semantics rollout"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版 degraded 语义和 docs / guardrail 混在同一个 foundation plan。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。
- Iteration 3 (`2026-04-03`): Approved，统一补齐 Python 3.12 dev 环境前置与 buildability 约束后，active plan set reviewer 已确认无新的阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-shared-degraded-semantics.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。
