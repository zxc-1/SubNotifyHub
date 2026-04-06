# Crawler Validate Cron Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `services/crawler/run_handlers.py::validate_cron` 收成“边界层 handler + 纯 helper”，去掉 broad catch，并补齐 handler / delegation / guardrail 测试。

**Architecture:** 本计划只处理 `validate_cron` 这一处热点，不扩散到其他 crawler handler。实现方式是在 `run_handlers.py` 内抽私有 helper，保留 `CrawlerAdminUsecase.validate_cron()` 的现有委托关系不变；通过一个新的 handler 单测文件锁住非法表达式、成功预览、`ValueError` 降级和意外异常冒泡，再同步 broad-exception baseline。执行时配合 @superpowers:test-driven-development、@superpowers:subagent-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, pytest, crawler unit tests, broad-exception contract tests

---

## File Map

- Modify: `services/crawler/run_handlers.py`
- Modify: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Create: `tests/unit/test_crawler_run_handlers_validate_cron.py`
- Modify: `tools/baselines/broad_exception_paths.txt`

### Task 1: 收口 validate_cron handler 边界并锁住 delegation / guardrail

**Files:**
- Create: `tests/unit/test_crawler_run_handlers_validate_cron.py`
- Modify: `services/crawler/run_handlers.py`
- Modify: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Modify: `tools/baselines/broad_exception_paths.txt`

- [ ] **Step 1: 写测试，覆盖 4 条 handler 主路径并锁住 delegation**

```python
from __future__ import annotations

import pytest
from typing import Any

from services.crawler import run_handlers
from services.crawler.usecases import CrawlerAdminUsecase
from services.crawler.usecases import _resp_err, _resp_ok


@pytest.mark.asyncio
async def test_validate_cron_returns_next_runs_when_preview_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_handlers, "_validate_cron_expr_message", lambda expr: None)
    monkeypatch.setattr(run_handlers, "_preview_next_runs", lambda *, expr, count=5: ["2026-04-05T03:00:00"])

    resp = await run_handlers.validate_cron(expr="0 3 * * *", resp_ok=_resp_ok, resp_err=_resp_err)

    assert resp == _resp_ok({"next_runs": ["2026-04-05T03:00:00"]})


@pytest.mark.asyncio
async def test_validate_cron_returns_invalid_cron_error_when_expr_check_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_handlers, "_validate_cron_expr_message", lambda expr: "bad cron")
    monkeypatch.setattr(
        run_handlers,
        "_preview_next_runs",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("非法表达式时不该继续预览")),
    )

    resp = await run_handlers.validate_cron(expr="bad", resp_ok=_resp_ok, resp_err=_resp_err)

    assert resp == _resp_err("INVALID_CRON", "bad cron")


@pytest.mark.asyncio
async def test_validate_cron_propagates_unexpected_preview_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_handlers, "_validate_cron_expr_message", lambda expr: None)

    def _boom(*, expr: str, count: int = 5):
        raise RuntimeError("unexpected preview failure")

    monkeypatch.setattr(run_handlers, "_preview_next_runs", _boom)

    with pytest.raises(RuntimeError, match="unexpected preview failure"):
        await run_handlers.validate_cron(expr="*/5 * * * *", resp_ok=_resp_ok, resp_err=_resp_err)


@pytest.mark.asyncio
async def test_validate_cron_returns_empty_next_runs_when_preview_value_error_is_degraded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_handlers, "_validate_cron_expr_message", lambda expr: None)

    def _value_error(*, expr: str, count: int = 5):
        raise ValueError("preview parse failed")

    monkeypatch.setattr(run_handlers, "_preview_next_runs", _value_error)

    resp = await run_handlers.validate_cron(expr="*/5 * * * *", resp_ok=_resp_ok, resp_err=_resp_err)

    assert resp == _resp_ok({"next_runs": []})


@pytest.mark.asyncio
async def test_validate_cron_delegates_to_run_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "validate_cron"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(run_handlers, "validate_cron", _fake_handler)

    resp = await uc.validate_cron(expr="*/10 * * * *")

    assert resp is marker
    assert seen["request"] is request
    assert seen["expr"] == "*/10 * * * *"
    assert callable(seen["resp_ok"])
    assert callable(seen["resp_err"])
```

这一步要同时锁住：

- handler 4 条主路径：成功预览、非法表达式短路、`ValueError` 降级、意外异常冒泡。
- `CrawlerAdminUsecase.validate_cron()` 的既有 delegation。

其中 handler 测试当前应当先红；delegation 测试是 characterization lock，正常会先绿。

- [ ] **Step 2: 跑定向测试，确认 handler 红灯而 delegation lock 已纳入同一轮验证**

Run: `uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/unit/test_crawler_run_handlers_validate_cron.py tests/unit/test_crawler_admin_handlers_pr10.py -k 'validate_cron' -q`
Expected: FAIL；失败应来自 handler 红测（当前还没有 helper seam，而且异常边界不符合预期），delegation test 可以先绿。

- [ ] **Step 3: 写最小实现并同步 broad-exception baseline**

```python
def _validate_cron_expr_message(expr: str) -> str | None:
    from crawler.scheduler.cron import validate_cron_expr

    ok, err = validate_cron_expr(expr)
    return None if ok else err or "invalid_cron"


def _preview_next_runs(expr: str, *, count: int = 5, now_fn: Any | None = None) -> list[str]:
    from datetime import datetime
    from crawler.scheduler.cron import next_run_after

    current_now = now_fn or datetime.now
    runs: list[str] = []
    cur = current_now().replace(second=0, microsecond=0)
    for _ in range(count):
        cur = next_run_after(expr, after=cur)
        runs.append(cur.isoformat())
    return runs


async def validate_cron(*, expr: str, resp_ok: Any, resp_err: Any, **_unused: Any) -> dict[str, Any]:
    err = _validate_cron_expr_message(expr)
    if err is not None:
        return resp_err("INVALID_CRON", err)
    try:
        next_runs = _preview_next_runs(expr)
    except ValueError:
        next_runs = []
    return resp_ok({"next_runs": next_runs})
```

同时把 `tools/baselines/broad_exception_paths.txt` 里的 `services/crawler/run_handlers.py::validate_cron` 删掉。不要顺手改别的 handler，也不要重写 `crawler/scheduler/cron.py`。

- [ ] **Step 4: 复跑 handler / delegation / broad-exception 三类验证**

Run: `uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/unit/test_crawler_run_handlers_validate_cron.py tests/unit/test_crawler_admin_handlers_pr10.py -k 'validate_cron' -q`
Expected: PASS；handler 4 条用例和 delegation lock 都通过。

Run: `uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/contract/test_no_broad_exception_outside_boundaries.py -q`
Expected: PASS；broad-exception contract fresh 通过，`validate_cron` 不再出现在 baseline 中。

- [ ] **Step 5: 提交**

```bash
git add services/crawler/run_handlers.py tests/unit/test_crawler_run_handlers_validate_cron.py tests/unit/test_crawler_admin_handlers_pr10.py tools/baselines/broad_exception_paths.txt
git commit -m "refactor(crawler): 收口 validate_cron 边界与异常"
```

## Review Loop

- Plan reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/docs/superpowers/specs/2026-04-05-crawler-validate-cron-design.md`
- Iteration 1 (`2026-04-05`): Issues Found，漏写“成功预览 / ValueError 降级”两条 handler 用例，且 delegation lock 放得太晚。
- Iteration 2 (`2026-04-05`): Issues Found，Step 4 把 `-k 'validate_cron'` 和 contract 文件写在同一条命令里，导致 broad-exception contract 实际被 deselect。
- Iteration 3 (`2026-04-05`): Pending reviewer feedback。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-05-crawler-validate-cron.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: 本线程用户已明确要求继续并偏好多子代理执行；若 plan review 通过，则默认进入 `Subagent-Driven`。
