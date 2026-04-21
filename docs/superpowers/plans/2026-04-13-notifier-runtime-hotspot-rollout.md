# Notifier Runtime Hotspot Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `notifier/worker.py` 和 `notifier/telegram/telegram_notifier.py` 从“阶段逻辑仍过胖”的状态继续收成更稳定的 runtime seam，让 worker lifecycle、enqueue/retry、telegram pipeline、transport fallback 各有 owner。

**Architecture:** 这份计划沿用当前仓库已经存在的 `worker_enqueue_flow.py`、`worker_runtime_flow.py` 和 Telegram send helper 链，不推倒重来；重点是继续把残余的 lifecycle glue、fallback caller、chunk/image pipeline 和 metrics finalize 从主文件里抽到更明确的 owner 上，并补 contract 防止逻辑回流。

**Tech Stack:** Python 3.12、pytest、asyncio worker runtime、Telegram Bot API transport

---

**Parent Spec:** `docs/superpowers/specs/2026-04-13-governance-remediation-spec.md`

## File Map

- Create: `notifier/worker_lifecycle.py`
- Create: `notifier/worker_context.py`
- Create: `notifier/telegram/telegram_send_pipeline.py`
- Create: `notifier/telegram/telegram_fallback_caller.py`
- Create: `tests/unit/test_notifier_worker_owner_boundary.py`
- Create: `tests/unit/test_telegram_notifier_owner_boundary.py`
- Modify: `notifier/worker.py`
- Modify: `notifier/telegram/telegram_notifier.py`
- Modify: `tests/unit/test_notifier_pipeline_pr6.py`
- Modify: `tests/unit/test_residual_hotspots_pr17.py`

### Task 1: 先把 worker lifecycle 与 context seam 收干净

**Files:**
- Create: `notifier/worker_lifecycle.py`
- Create: `notifier/worker_context.py`
- Create: `tests/unit/test_notifier_worker_owner_boundary.py`
- Modify: `notifier/worker.py`
- Modify: `tests/unit/test_notifier_pipeline_pr6.py`
- Test: `tests/unit/test_notifier_worker_owner_boundary.py`
- Test: `tests/unit/test_notifier_pipeline_pr6.py`

- [ ] **Step 1: 写失败测试，锁 `NotificationWorker` 不再自持生命周期大段逻辑**

```python
from pathlib import Path


def test_notification_worker_moves_lifecycle_helpers_out_of_main_file() -> None:
    source = Path("notifier/worker.py").read_text(encoding="utf-8")
    assert "async def start(" not in source or "prune_deadletter_files" not in source
    assert "async def stop(" not in source or "self._delayed_tasks" not in source
```

- [ ] **Step 2: 跑测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_notifier_worker_owner_boundary.py \
  tests/unit/test_notifier_pipeline_pr6.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，新增 lifecycle/context owner**

要求：
- lifecycle owner 负责 start/stop
- context owner 负责 trace/kind/dedup envelope 准备
- `NotificationWorker` 退化成 facade

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_notifier_worker_owner_boundary.py \
  tests/unit/test_notifier_pipeline_pr6.py \
  tests/unit/test_residual_hotspots_pr17.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add notifier/worker_lifecycle.py notifier/worker_context.py notifier/worker.py tests/unit/test_notifier_worker_owner_boundary.py tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_residual_hotspots_pr17.py
git commit -m "refactor(notifier): 收口 worker lifecycle 与 context owner"
```

### Task 2: 把 Telegram fallback caller 和 send pipeline 从主 notifier 文件抽出去

**Files:**
- Create: `notifier/telegram/telegram_send_pipeline.py`
- Create: `notifier/telegram/telegram_fallback_caller.py`
- Create: `tests/unit/test_telegram_notifier_owner_boundary.py`
- Modify: `notifier/telegram/telegram_notifier.py`
- Modify: `tests/unit/test_notifier_pipeline_pr6.py`
- Test: `tests/unit/test_telegram_notifier_owner_boundary.py`

- [ ] **Step 1: 写失败测试，锁 `telegram_notifier.py` 不再自持 `_LocalTelegramCaller` 与 send pipeline glue**

```python
from pathlib import Path


def test_telegram_notifier_moves_fallback_caller_and_send_pipeline_out() -> None:
    source = Path("notifier/telegram/telegram_notifier.py").read_text(encoding="utf-8")
    assert "class _LocalTelegramCaller" not in source
    assert "def _build_image_candidates(" not in source
```

- [ ] **Step 2: 跑测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_telegram_notifier_owner_boundary.py \
  tests/unit/test_notifier_pipeline_pr6.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，新增 fallback caller 与 send pipeline owner**

要求：
- fallback caller 只负责本地 httpx 调用和 parse_mode fallback
- send pipeline 负责 image candidates、caption entities、formatted chunk glue
- `TelegramNotifier` 仅做 orchestration

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_telegram_notifier_owner_boundary.py \
  tests/unit/test_notifier_pipeline_pr6.py \
  tests/unit/test_settings_and_notifier_package_live_exports_pr65.py
PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths \
  notifier/worker.py \
  notifier/telegram/telegram_notifier.py \
  notifier/worker_lifecycle.py \
  notifier/worker_context.py \
  notifier/telegram/telegram_send_pipeline.py \
  notifier/telegram/telegram_fallback_caller.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add notifier/telegram/telegram_send_pipeline.py notifier/telegram/telegram_fallback_caller.py notifier/telegram/telegram_notifier.py tests/unit/test_telegram_notifier_owner_boundary.py tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_settings_and_notifier_package_live_exports_pr65.py
git commit -m "refactor(notifier): 收口 telegram notifier owner"
```
