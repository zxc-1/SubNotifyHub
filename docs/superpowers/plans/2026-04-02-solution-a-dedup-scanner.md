# Solution A Dedup Scanner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 dedup scanner 的 source adapter、progress、enrich/filter helper 从 `scanner_sources.py` 拆出去，让 source orchestrator 只负责调度。

**Architecture:** 本计划只处理 dedup scanner source 域。`PR-A5` 先拆 cloud115 / emby adapter，`PR-A6` 再拆 progress、enrich、filter 和 selector wrapper。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, pytest, property tests, existing dedup pipeline
**Execution Environment:** 先在仓库根目录执行 `python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文所有 `python3 -m pytest -q ...` 与 `python3 - <<'PY'` 命令都默认在这个已激活的 Python 3.12 dev 环境里运行，不要直接用系统默认 `python3`。

---

## File Map

- Modify: `services/dedup/services/scanner_sources.py`
- Create: `services/dedup/services/scanner_sources_cloud115.py`
- Create: `services/dedup/services/scanner_sources_emby.py`
- Create: `services/dedup/services/scanner_source_progress.py`
- Create: `services/dedup/services/scanner_source_enrich.py`
- Create: `services/dedup/services/scanner_source_filters.py`
- Create: `tests/unit/test_scanner_sources_refactor.py`

### Task 1: PR-A5 抽出 cloud115 adapter

**Files:**
- Modify: `services/dedup/services/scanner_sources.py`
- Create: `services/dedup/services/scanner_sources_cloud115.py`
- Create: `tests/unit/test_scanner_sources_refactor.py`

- [ ] **Step 1: 写失败测试，锁定 `scan_cloud115(...)` 变成 thin wrapper**

```python
from pathlib import Path


def test_scanner_sources_imports_cloud115_adapter() -> None:
    text = Path("services/dedup/services/scanner_sources.py").read_text(encoding="utf-8")
    assert "from .scanner_sources_cloud115 import scan_cloud115_source" in text
    assert "async def scan_cloud115(" in text
```

- [ ] **Step 2: 跑定向测试确认现在会红**

Run: `python3 -m pytest -q tests/unit/test_scanner_sources_refactor.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# services/dedup/services/scanner_sources_cloud115.py
from __future__ import annotations

from typing import Any, Callable, List, Optional


async def scan_cloud115_source(
    scanner: Any,
    task_id: str,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> List[Any]:
    files: List[Any] = []
    # 将当前 `scanner_sources.py::scan_cloud115(...)` 的完整函数体原样迁入此处。
    return files


# services/dedup/services/scanner_sources.py
from .scanner_sources_cloud115 import scan_cloud115_source


async def scan_cloud115(scanner: Any, task_id: str, options: Any, progress_callback: Optional[Callable[[Any], None]] = None) -> List[Any]:
    return await scan_cloud115_source(scanner, task_id, options, progress_callback)
```

保持 `_resolve_start_cid(...)`、`_scan_115_directory(...)` 和 `_consume_115_items(...)` 的行为不变，只改 owner 文件。

- [ ] **Step 4: 复跑 dedup 定向测试**

Run: `python3 -m pytest -q tests/unit/test_scanner_sources_refactor.py tests/property/test_parallel_scan_properties.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/dedup/services/scanner_sources.py services/dedup/services/scanner_sources_cloud115.py tests/unit/test_scanner_sources_refactor.py
git commit -m "refactor: extract cloud115 scanner adapter"
```

### Task 2: PR-A5 抽出 emby adapter

**Files:**
- Modify: `services/dedup/services/scanner_sources.py`
- Create: `services/dedup/services/scanner_sources_emby.py`
- Modify: `tests/unit/test_scanner_sources_refactor.py`

- [ ] **Step 1: 写失败测试，锁定 `scan_emby(...)` 变成 thin wrapper**

```python
from pathlib import Path


def test_scanner_sources_imports_emby_adapter() -> None:
    text = Path("services/dedup/services/scanner_sources.py").read_text(encoding="utf-8")
    assert "from .scanner_sources_emby import scan_emby_source" in text
    assert "async def scan_emby(" in text
```

- [ ] **Step 2: 跑定向测试确认现在会红**

Run: `python3 -m pytest -q tests/unit/test_scanner_sources_refactor.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# services/dedup/services/scanner_sources_emby.py
from __future__ import annotations

from typing import Any, Callable, List, Optional


async def scan_emby_source(
    scanner: Any,
    task_id: str,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> List[Any]:
    files: List[Any] = []
    # 将当前 `scanner_sources.py::scan_emby(...)` 的完整函数体原样迁入此处。
    return files


# services/dedup/services/scanner_sources.py
from .scanner_sources_emby import scan_emby_source


async def scan_emby(scanner: Any, task_id: str, options: Any, progress_callback: Optional[Callable[[Any], None]] = None) -> List[Any]:
    return await scan_emby_source(scanner, task_id, options, progress_callback)
```

不要顺手改 `_load_emby_context(...)`、`_build_emby_params(...)` 的参数形状。

- [ ] **Step 4: 复跑 dedup source 回归**

Run: `python3 -m pytest -q tests/unit/test_scanner_sources_refactor.py tests/property/test_parallel_scan_properties.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/dedup/services/scanner_sources.py services/dedup/services/scanner_sources_emby.py tests/unit/test_scanner_sources_refactor.py
git commit -m "refactor: extract emby scanner adapter"
```

### Task 3: PR-A6 抽出 progress notifier

**Files:**
- Modify: `services/dedup/services/scanner_sources.py`
- Create: `services/dedup/services/scanner_source_progress.py`
- Modify: `tests/unit/test_scanner_sources_refactor.py`

- [ ] **Step 1: 写失败测试，锁定 `_notify_source_progress(...)` 不再留在 orchestrator**

```python
from pathlib import Path


def test_scanner_sources_imports_progress_notifier() -> None:
    text = Path("services/dedup/services/scanner_sources.py").read_text(encoding="utf-8")
    assert "from .scanner_source_progress import notify_source_progress" in text
    assert "async def _notify_source_progress" not in text
```

- [ ] **Step 2: 跑定向测试确认当前未拆分**

Run: `python3 -m pytest -q tests/unit/test_scanner_sources_refactor.py tests/property/test_incremental_scan.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# services/dedup/services/scanner_source_progress.py
from __future__ import annotations

from typing import Any, Callable, Optional


async def notify_source_progress(
    scanner: Any,
    task_id: str,
    scanned_count: int,
    current_path: str,
    progress_callback: Optional[Callable[[Any], None]],
) -> None:
    await scanner._task_store.update_task(
        task_id,
        progress=min(45.0, scanned_count / 100),
        scanned_count=scanned_count,
        current_path=current_path[:50],
    )
    if progress_callback:
        task = await scanner._task_store.get_task(task_id)
        if task:
            progress_callback(task)
```

`scanner_sources.py` 里所有 `_notify_source_progress(...)` 调用都改成 `notify_source_progress(...)`。

- [ ] **Step 4: 复跑 progress 相关回归**

Run: `python3 -m pytest -q tests/unit/test_scanner_sources_refactor.py tests/property/test_incremental_scan.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/dedup/services/scanner_sources.py services/dedup/services/scanner_source_progress.py tests/unit/test_scanner_sources_refactor.py
git commit -m "refactor: extract scanner source progress notifier"
```

### Task 4: PR-A6 抽出 enrich / filter helper

**Files:**
- Modify: `services/dedup/services/scanner_sources.py`
- Create: `services/dedup/services/scanner_source_enrich.py`
- Create: `services/dedup/services/scanner_source_filters.py`
- Modify: `tests/unit/test_scanner_sources_refactor.py`

- [ ] **Step 1: 写失败测试，锁定 `_enrich_media_file(...)` 与 `_should_keep_115_file(...)` 不再留在 orchestrator**

```python
from pathlib import Path


def test_scanner_sources_imports_enrich_and_filter_helpers() -> None:
    text = Path("services/dedup/services/scanner_sources.py").read_text(encoding="utf-8")
    assert "from .scanner_source_enrich import enrich_media_file" in text
    assert "from .scanner_source_filters import should_keep_115_file" in text
    assert "def _enrich_media_file" not in text
    assert "def _should_keep_115_file" not in text
```

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `python3 -m pytest -q tests/unit/test_scanner_sources_refactor.py tests/property/test_incremental_scan.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# services/dedup/services/scanner_source_enrich.py
from __future__ import annotations

from typing import Any

from . import scanner as core


def enrich_media_file(file_info: Any) -> None:
    file_info.resolution = core.detect_resolution(file_info.path)
    file_info.codec = core.detect_codec(file_info.path)
    file_info.source = core.detect_source(file_info.path)
    file_info.has_chinese_sub = core.detect_chinese_sub(file_info.path)
    file_info.is_uncensored = core.detect_uncensored(file_info.path)
    file_info.media_id = core.extract_media_id_from_path(file_info.path)


# services/dedup/services/scanner_source_filters.py
from __future__ import annotations

from typing import Any

from . import scanner as core


def should_keep_115_file(options: Any, file_info: Any) -> bool:
    if options.video_only and not core.is_video_file(file_info.name):
        return False
    if options.path_filter and options.path_filter not in file_info.path:
        return False
    return True
```

然后把 `_consume_115_items(...)` 中对应调用改成新 helper。

- [ ] **Step 4: 复跑 enrich/filter 相关回归**

Run: `python3 -m pytest -q tests/unit/test_scanner_sources_refactor.py tests/property/test_incremental_scan.py tests/unit/test_dedup_scan_store_pr8.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/dedup/services/scanner_sources.py services/dedup/services/scanner_source_enrich.py services/dedup/services/scanner_source_filters.py tests/unit/test_scanner_sources_refactor.py
git commit -m "refactor: extract scanner source enrich and filter helpers"
```

### Task 5: PR-A6 瘦身 `scanner_sources.py` 的 selector 外观

**Files:**
- Modify: `services/dedup/services/scanner_sources.py`
- Modify: `tests/unit/test_scanner_sources_refactor.py`

- [ ] **Step 1: 写失败测试，锁定 orchestrator 只保留 wrapper / selector**

```python
from pathlib import Path


def test_scanner_sources_file_is_only_adapter_selector() -> None:
    text = Path("services/dedup/services/scanner_sources.py").read_text(encoding="utf-8")
    assert "_consume_115_items" not in text
    assert "_load_emby_context" not in text
```

- [ ] **Step 2: 跑定向测试确认文件仍然过胖**

Run: `python3 -m pytest -q tests/unit/test_scanner_sources_refactor.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
from .scanner_source_enrich import enrich_media_file
from .scanner_source_filters import should_keep_115_file
from .scanner_source_progress import notify_source_progress
from .scanner_sources_cloud115 import scan_cloud115_source
from .scanner_sources_emby import scan_emby_source

__all__ = ["scan_cloud115", "scan_emby", "parse_115_item"]
```

`scanner_sources.py` 最终只保留 import、对外导出的 wrapper、以及 `parse_115_item(...)` 这种短兼容入口。

- [ ] **Step 4: 复跑 dedup 全链回归**

Run: `python3 -m pytest -q tests/unit/test_scanner_sources_refactor.py tests/property/test_parallel_scan_properties.py tests/property/test_incremental_scan.py tests/unit/test_dedup_scan_store_pr8.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/dedup/services/scanner_sources.py tests/unit/test_scanner_sources_refactor.py
git commit -m "refactor: thin scanner source orchestrator surface"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版 `PR-A5 / PR-A6` 每个 PR 都只有一个大 Task。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。
- Iteration 3 (`2026-04-03`): Approved，统一补齐 Python 3.12 dev 环境前置与 buildability 约束后，active plan set reviewer 已确认无新的阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-dedup-scanner.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。
