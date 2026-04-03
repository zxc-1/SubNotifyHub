# Solution A Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 dashboard 的 Emby 拉取、service health 读取和 weekly assembler 从 `dashboard_service_loader.py` 拆出去，让 loader 只保留 orchestration。

**Architecture:** 本计划只处理 dashboard 域。先单独抽 `load_emby_recent_added(...)`，再拆 `service health + label` helper，最后把 weekly assembler 和 loader 入口收薄。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, pytest, FastAPI-side services, structured bizlog
**Execution Environment:** 先在仓库根目录执行 `python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文所有 `python3 -m pytest -q ...` 与 `python3 - <<'PY'` 命令都默认在这个已激活的 Python 3.12 dev 环境里运行，不要直接用系统默认 `python3`。

---

## File Map

- Modify: `services/pages/dashboard_service_loader.py`
- Create: `services/pages/dashboard/providers_emby.py`
- Create: `services/pages/dashboard/providers_health.py`
- Create: `services/pages/dashboard/assemblers.py`
- Create: `tests/unit/test_dashboard_service_loader_refactor.py`

### Task 1: PR-A4 抽出 Emby provider

**Files:**
- Modify: `services/pages/dashboard_service_loader.py`
- Create: `services/pages/dashboard/providers_emby.py`
- Create: `tests/unit/test_dashboard_service_loader_refactor.py`

- [ ] **Step 1: 写失败测试，锁定 loader 不再自带 `_load_emby_recent_added` 函数体**

```python
from pathlib import Path


def test_dashboard_loader_imports_emby_provider() -> None:
    text = Path("services/pages/dashboard_service_loader.py").read_text(encoding="utf-8")
    assert "from services.pages.dashboard.providers_emby import load_emby_recent_added" in text
    assert "async def _load_emby_recent_added" not in text
```

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `python3 -m pytest -q tests/unit/test_dashboard_service_loader_refactor.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# services/pages/dashboard/providers_emby.py
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any


async def load_emby_recent_added(*, app: Any, cur_settings: Any, days: int = 7) -> list[dict[str, Any]]:
    base = str(getattr(cur_settings, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
    api_key = str(getattr(cur_settings, "EMBY_API_KEY", "") or "").strip()
    if not base or not api_key or app is None:
        return []
    # 将当前 `dashboard_service_loader.py::_load_emby_recent_added(...)` 的完整函数体原样剪切到这里。


# services/pages/dashboard_service_loader.py
from services.pages.dashboard.providers_emby import load_emby_recent_added
```

在 `load_dashboard_service_context(...)` 里把原来的 `_load_emby_recent_added(...)` 调用替换成 `load_emby_recent_added(...)`，不要顺手改返回结构。

- [ ] **Step 4: 复跑 dashboard 定向测试**

Run: `python3 -m pytest -q tests/unit/test_dashboard_service_loader_refactor.py tests/unit/test_dashboard_view_models_pr3.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/pages/dashboard_service_loader.py services/pages/dashboard/providers_emby.py tests/unit/test_dashboard_service_loader_refactor.py
git commit -m "refactor: extract dashboard emby provider"
```

### Task 2: PR-A4 抽出 health 读取与 label helper

**Files:**
- Modify: `services/pages/dashboard_service_loader.py`
- Create: `services/pages/dashboard/providers_health.py`
- Create: `services/pages/dashboard/assemblers.py`
- Modify: `tests/unit/test_dashboard_service_loader_refactor.py`

- [ ] **Step 1: 写失败测试，锁定 `_get_service_health` 与 `_label` 不再留在 loader**

```python
from pathlib import Path


def test_dashboard_loader_no_longer_owns_health_and_label_helpers() -> None:
    text = Path("services/pages/dashboard_service_loader.py").read_text(encoding="utf-8")
    assert "def _get_service_health" not in text
    assert "def _label" not in text
```

- [ ] **Step 2: 跑定向测试确认未拆分前会红**

Run: `python3 -m pytest -q tests/unit/test_dashboard_service_loader_refactor.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# services/pages/dashboard/providers_health.py
from __future__ import annotations

from typing import Any

def get_service_health(services: Any, name: str) -> dict[str, Any]:
    if not isinstance(services, dict):
        return {}
    value = services.get(name)
    return value if isinstance(value, dict) else {}


# services/pages/dashboard/assemblers.py
def build_service_label(*, configured: bool, ok: bool, latency_ms: int = 0, err: str = "") -> tuple[str, str]:
    if not configured:
        return "未配置", ""
    if ok:
        return (f"OK {int(latency_ms)}ms", "") if latency_ms else ("OK", "")
    error = str(err or "").strip()
    if error.startswith("http_"):
        error = error.replace("http_", "HTTP ")
    if error == "unauthorized":
        error = "未授权/过期"
    if error == "no_response":
        error = "无响应"
    if error == "token_missing":
        error = "待刷新"
    if len(error) > 20:
        error = error[:20] + "…"
    return (f"FAIL: {error}", str(err or "")) if error else ("FAIL", str(err or ""))
```

然后在 `dashboard_service_loader.py` 中只保留 import 和调用，不再定义这两个 helper。

- [ ] **Step 4: 复跑 dashboard health 回归**

Run: `python3 -m pytest -q tests/unit/test_dashboard_service_loader_refactor.py tests/unit/test_dashboard_view_models_pr3.py tests/unit/test_dashboard_services_usecase.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/pages/dashboard_service_loader.py services/pages/dashboard/providers_health.py services/pages/dashboard/assemblers.py tests/unit/test_dashboard_service_loader_refactor.py
git commit -m "refactor: extract dashboard health and label helpers"
```

### Task 3: PR-A4 抽出 weekly assembler 并薄化 loader 入口

**Files:**
- Modify: `services/pages/dashboard_service_loader.py`
- Modify: `services/pages/dashboard/assemblers.py`
- Modify: `tests/unit/test_dashboard_service_loader_refactor.py`

- [ ] **Step 1: 写失败测试，锁定 weekly assembler 不再留在 loader**

```python
from pathlib import Path


def test_dashboard_loader_no_longer_owns_weekly_assembler() -> None:
    text = Path("services/pages/dashboard_service_loader.py").read_text(encoding="utf-8")
    assert "def _build_weekly_from_recent_items" not in text
```

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `python3 -m pytest -q tests/unit/test_dashboard_service_loader_refactor.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# services/pages/dashboard/assemblers.py
from datetime import datetime, timedelta, timezone
from typing import Any

from core.time_utils import parse_iso_datetime_utc
from services.pages.view_models import WeeklyVM


def build_weekly_from_recent_items(recent_items: list[Any]) -> WeeklyVM:
    weekly = WeeklyVM()
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    for item in recent_items:
        added_at = getattr(item, "added_at", None)
        if isinstance(added_at, str):
            added_at = parse_iso_datetime_utc(added_at)
        if not isinstance(added_at, datetime):
            continue
        added_at = added_at.replace(tzinfo=timezone.utc) if added_at.tzinfo is None else added_at.astimezone(timezone.utc)
        if added_at <= week_ago:
            continue
        media_type = (getattr(item, "media_type", "") or "").lower()
        if media_type == "movie":
            weekly.movie += 1
        elif media_type in {"episode", "series"}:
            weekly.series += 1
        else:
            weekly.other += 1
        weekly.total += 1
    return weekly
```

`load_dashboard_service_context(...)` 里只保留取数顺序、stats patch 聚合和 assembler 调用，不再内嵌 helper 定义。

- [ ] **Step 4: 复跑 dashboard 全量相关回归**

Run: `python3 -m pytest -q tests/unit/test_dashboard_service_loader_refactor.py tests/unit/test_dashboard_view_models_pr3.py tests/unit/test_dashboard_services_usecase.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/pages/dashboard_service_loader.py services/pages/dashboard/assemblers.py tests/unit/test_dashboard_service_loader_refactor.py
git commit -m "refactor: thin dashboard loader orchestration"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版只有一个大 Task，Step 3 同时拆 provider、health、assembler。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。
- Iteration 3 (`2026-04-03`): Approved，统一补齐 Python 3.12 dev 环境前置与 buildability 约束后，active plan set reviewer 已确认无新的阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-dashboard.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。
