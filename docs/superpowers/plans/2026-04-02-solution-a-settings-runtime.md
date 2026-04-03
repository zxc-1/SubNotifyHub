# Solution A Settings Runtime Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `settings/runtime.py` 从 binding、reload、rescue、health 混编文件拆成多个聚焦模块，同时保留现有 public facade。

**Architecture:** 本计划只处理 settings runtime 域。`PR-A9` 先拆 binding / reload，`PR-A10` 再拆 rescue / health，并把 `runtime.py` 收回为 facade。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, contextvars, asyncio, pydantic settings, pytest
**Execution Environment:** 先在仓库根目录执行 `python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文所有 `python3 -m pytest -q ...` 与 `python3 - <<'PY'` 命令都默认在这个已激活的 Python 3.12 dev 环境里运行，不要直接用系统默认 `python3`。

---

## File Map

- Modify: `settings/runtime.py`
- Create: `settings/runtime_binding.py`
- Create: `settings/runtime_reload.py`
- Create: `settings/runtime_rescue.py`
- Create: `settings/runtime_health.py`
- Create: `tests/unit/test_settings_runtime_split.py`

### Task 1: PR-A9 抽出 binding / proxy owner

**Files:**
- Modify: `settings/runtime.py`
- Create: `settings/runtime_binding.py`
- Create: `tests/unit/test_settings_runtime_split.py`

- [ ] **Step 1: 写失败测试，锁定 `SettingsProxy` 和 binding helper 不再留在 `runtime.py`**

```python
from pathlib import Path


def test_runtime_module_imports_binding_owner() -> None:
    text = Path("settings/runtime.py").read_text(encoding="utf-8")
    assert "from settings.runtime_binding import SettingsProxy, bind_settings, reset_settings, get_settings_optional" in text
    assert "class SettingsProxy" not in text
```

- [ ] **Step 2: 跑定向测试确认会红**

Run: `python3 -m pytest -q tests/unit/test_settings_runtime_split.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# settings/runtime_binding.py
from __future__ import annotations

import contextvars
from typing import Optional

from .all import Settings

_SETTINGS_CVAR: contextvars.ContextVar[Optional[object]] = contextvars.ContextVar("emby_notifier_settings", default=None)


class SettingsProxy:
    __slots__ = ("_current",)

    def __init__(self, current: Settings) -> None:
        object.__setattr__(self, "_current", current)

    def swap(self, new_settings: Settings) -> None:
        object.__setattr__(self, "_current", new_settings)

    def unwrap(self) -> Settings:
        return object.__getattribute__(self, "_current")
```

把 `bind_settings(...)`、`reset_settings(...)`、`get_settings_optional(...)` 一并迁过去，`runtime.py` 改成 import + re-export。

- [ ] **Step 4: 复跑定向测试**

Run: `python3 -m pytest -q tests/unit/test_settings_runtime_split.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add settings/runtime.py settings/runtime_binding.py tests/unit/test_settings_runtime_split.py
git commit -m "refactor: extract settings runtime binding owner"
```

### Task 2: PR-A9 抽出 reload bus

**Files:**
- Modify: `settings/runtime.py`
- Create: `settings/runtime_reload.py`
- Modify: `tests/unit/test_settings_runtime_split.py`

- [ ] **Step 1: 写失败测试，锁定 `SettingsBus` 不再留在 `runtime.py`**

```python
from pathlib import Path


def test_runtime_module_imports_reload_bus() -> None:
    text = Path("settings/runtime.py").read_text(encoding="utf-8")
    assert "from settings.runtime_reload import SettingsBus, get_settings_bus" in text
    assert "class SettingsBus" not in text
```

- [ ] **Step 2: 跑定向测试确认会红**

Run: `python3 -m pytest -q tests/unit/test_settings_runtime_split.py tests/contract/test_settings_runtime_validity.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# settings/runtime_reload.py
from __future__ import annotations

import asyncio
from typing import Optional


class SettingsBus:
    __slots__ = ("_version", "_event")

    def __init__(self) -> None:
        self._version = 0
        self._event: Optional[asyncio.Event] = None

    def version(self) -> int:
        return int(self._version)
```

把 `_ensure_event(...)`、`publish(...)`、`wait_for_update(...)` 和 `get_settings_bus(...)` 一起迁出，保持现有异步语义不变。

- [ ] **Step 4: 复跑 reload 相关回归**

Run: `python3 -m pytest -q tests/unit/test_settings_runtime_split.py tests/contract/test_settings_runtime_validity.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add settings/runtime.py settings/runtime_reload.py tests/unit/test_settings_runtime_split.py
git commit -m "refactor: extract settings runtime reload bus"
```

### Task 3: PR-A10 抽出 rescue builder

**Files:**
- Modify: `settings/runtime.py`
- Create: `settings/runtime_rescue.py`
- Modify: `tests/unit/test_settings_runtime_split.py`

- [ ] **Step 1: 写失败测试，锁定 `_construct_rescue_settings(...)` 不再留在 facade 文件**

```python
from pathlib import Path


def test_runtime_module_imports_rescue_builder() -> None:
    text = Path("settings/runtime.py").read_text(encoding="utf-8")
    assert "from settings.runtime_rescue import construct_rescue_settings, build_settings_best_effort" in text
    assert "def _construct_rescue_settings" not in text
```

- [ ] **Step 2: 跑定向测试确认会红**

Run: `python3 -m pytest -q tests/unit/test_settings_runtime_split.py tests/contract/test_settings_runtime_validity.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# settings/runtime_rescue.py
from __future__ import annotations

from typing import Any


def construct_rescue_settings(*, overrides: dict[str, Any] | None = None) -> Settings:
    data: dict[str, Any] = {}
    for name, field in getattr(Settings, "model_fields", {}).items():
        data[name] = field.get_default(call_default_factory=True)
    if overrides:
        data.update(dict(overrides))
    return Settings.model_construct(**data)
```

把 `_build_settings_or_raise(...)`、`_build_settings_best_effort(...)` 一起迁到 `runtime_rescue.py`，`runtime.py` 只保留 facade 调用。

- [ ] **Step 4: 复跑 rescue 相关回归**

Run: `python3 -m pytest -q tests/unit/test_settings_runtime_split.py tests/contract/test_settings_runtime_validity.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add settings/runtime.py settings/runtime_rescue.py tests/unit/test_settings_runtime_split.py
git commit -m "refactor: extract settings runtime rescue builder"
```

### Task 4: PR-A10 抽出 health state 并薄化 facade

**Files:**
- Modify: `settings/runtime.py`
- Create: `settings/runtime_health.py`
- Modify: `tests/unit/test_settings_runtime_split.py`

- [ ] **Step 1: 写失败测试，锁定 `get_settings_load_errors()` / `in_safe_mode()` 不再留在 facade**

```python
from pathlib import Path


def test_runtime_module_imports_health_state() -> None:
    text = Path("settings/runtime.py").read_text(encoding="utf-8")
    assert "from settings.runtime_health import get_settings_load_errors, in_safe_mode" in text
    assert "def get_settings_load_errors" not in text
    assert "def in_safe_mode" not in text
```

- [ ] **Step 2: 跑定向测试确认会红**

Run: `python3 -m pytest -q tests/unit/test_settings_runtime_split.py tests/unit/test_compat_observability.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# settings/runtime_health.py
from __future__ import annotations

_SETTINGS_LOAD_ERRORS: list[str] = []
_SETTINGS_SAFE_MODE: bool = False


def get_settings_load_errors() -> list[str]:
    return list(_SETTINGS_LOAD_ERRORS)


def in_safe_mode() -> bool:
    return bool(_SETTINGS_SAFE_MODE)
```

`runtime.py` 最终只保留 import、singleton 管理、`reload_settings(...)` / `reload_settings_strict(...)` facade。

- [ ] **Step 4: 复跑 settings 全链回归**

Run: `python3 -m pytest -q tests/unit/test_settings_runtime_split.py tests/contract/test_settings_runtime_validity.py tests/unit/test_compat_observability.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add settings/runtime.py settings/runtime_health.py tests/unit/test_settings_runtime_split.py
git commit -m "refactor: extract settings runtime health state"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版把 binding/reload 和 rescue/health 都塞成各一个大 Task。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。
- Iteration 3 (`2026-04-03`): Approved，统一补齐 Python 3.12 dev 环境前置与 buildability 约束后，active plan set reviewer 已确认无新的阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-settings-runtime.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。
