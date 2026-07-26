# TG Rapid Readable Terminal Notification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace internal Rapid single-task terminal receipts with concise Chinese notifications that show only reliable file, destination, source, and failure-reason fields.

**Architecture:** Keep task IDs in watcher state and callback data, but resolve user-facing values inside `tg_bot/features/rapid/service.py` before formatting. Propagate the known filename/provider/target from direct and picker submissions, then recover missing values conservatively from persisted task fields for ID-only watcher reattachment.

**Tech Stack:** Python 3.12, asyncio, dataclasses, pytest, Ruff, existing Telegram bot and Netdisk Rapid services.

## Global Constraints

- Unknown display fields are omitted as whole lines; never render `-` placeholders.
- Do not render internal task IDs, `openlist`, raw provider enums, or internal error codes in terminal-notification bodies.
- Keep task IDs in watcher names, structured logging fields, and failure-button callback data.
- Treat `success` and `cleaned` as success; render explicit Chinese titles for `failed`, `cancelled`, and `skipped`.
- Preserve existing batch notifications, multi-task summaries, submit receipts, confirmation prompts, API contracts, and database schemas.
- Use no new production dependencies and keep all dynamic text behind `redact_rapid_text()`.
- Do not modify the existing user changes in `tg_bot/features/rapid/callbacks.py` or `tests/unit/test_tg_rapid_picker_callbacks.py`.

---

### Task 1: Resolve and Format Readable Single-Task Terminal Receipts

**Files:**
- Modify: `tg_bot/features/rapid/service.py:1-83,589-614,814-858`
- Test: `tests/unit/test_tg_rapid_terminal_notification.py`

**Interfaces:**
- Consumes: `RapidTaskNotificationContext`, persisted task fields `pending_name`, `source_path`, `target_cid`, `provider`, `error_message`, and existing `_terminal_failure_keyboard()`.
- Produces: `RapidTaskNotificationContext.file_name: str | None`, `_notification_file_name(ctx, task) -> str | None`, `_notification_target_label(ctx, task) -> str | None`, `_notification_provider_label(ctx, task) -> str | None`, and readable output from `_format_terminal_notification()`.

- [ ] **Step 1: Replace the terminal receipt expectations with readable behavior tests**

Update the existing success, failure, cancellation, and redaction tests and add these focused cases:

```python
def test_terminal_success_uses_readable_fields_and_hides_internal_values() -> None:
    task = SimpleNamespace(
        task_id="task-1",
        status="success",
        provider="openlist",
        pending_name="Movie.2026.mkv",
        source_path="https://pan.quark.cn/s/internal",
        target_cid="0",
        error_code=None,
        error_message=None,
    )
    text = service._format_terminal_notification(
        service.RapidTaskNotificationContext(
            chat_id=1001,
            task_id="task-1",
            provider="quark_share",
            target_label="115 默认目录",
        ),
        task,
        status="success",
    )
    assert text == "✅ 入库完成\n文件：Movie.2026.mkv\n保存到：115 默认目录\n来源：夸克"
    assert "task-1" not in text
    assert "openlist" not in text


@pytest.mark.parametrize(
    ("status", "title"),
    [("cleaned", "✅ 入库完成"), ("cancelled", "⚠️ 入库已取消"), ("skipped", "⚠️ 未执行入库")],
)
def test_terminal_status_uses_readable_chinese_title(status: str, title: str) -> None:
    task = SimpleNamespace(status=status, source_path="/mount/Movie.mkv", target_cid="0", provider="openlist")
    text = service._format_terminal_notification(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-1"),
        task,
        status=status,
    )
    assert text == f"{title}\n文件：Movie.mkv\n保存到：115 默认目录"


def test_terminal_notification_omits_unreliable_fields() -> None:
    task = SimpleNamespace(status="success", source_path="https://example.invalid/share/84", target_cid="invalid", provider="openlist")
    text = service._format_terminal_notification(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-84"),
        task,
        status="success",
    )
    assert text == "✅ 入库完成"
    assert "84" not in text
    assert "-" not in text


@pytest.mark.asyncio
async def test_failed_terminal_receipt_has_reason_and_failure_keyboard(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, dict[str, Any] | None]] = []

    class FakeFacade:
        async def get_task(self, task_id: str):
            return SimpleNamespace(
                task_id=task_id,
                status="failed",
                provider="openlist",
                pending_name="Movie.mkv",
                target_cid="0",
                error_code="TARGET_RAPID_MISS",
                error_message="目标目录不可写",
            )

    async def _fake_send(_chat_id: int, text: str, reply_markup: dict[str, Any] | None = None, **_kwargs: Any) -> None:
        sent.append((text, reply_markup))

    monkeypatch.setattr(service, "tg_send_message", _fake_send)
    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-failed", provider="quark_share"),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    text, keyboard = sent[0]
    assert text == "❌ 入库失败\n文件：Movie.mkv\n保存到：115 默认目录\n来源：夸克\n原因：目标目录不可写"
    assert "TARGET_RAPID_MISS" not in text
    assert "task-failed" not in text
    assert keyboard is not None
    assert "task-failed" in str(keyboard)
```

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_terminal_notification.py
```

Expected: FAIL because the formatter still emits `✅ 已入库 115`, raw provider/task fields, generic status lines, and the watcher does not pass the existing failure keyboard.

- [ ] **Step 3: Add conservative display-field resolvers and the new formatter**

Implement these behaviors in `service.py`:

```python
from services.netdisk_rapid.provider_registry import SUPPORTED_SHARE_PROVIDERS, dynamic_openlist_provider_specs, provider_for_host


@dataclass(frozen=True)
class RapidTaskNotificationContext:
    chat_id: int
    task_id: str
    provider: str | None = None
    target_label: str | None = None
    file_name: str | None = None


def _notification_file_name(ctx: RapidTaskNotificationContext, task: Any) -> str | None:
    for value in (ctx.file_name, getattr(task, "pending_name", None)):
        normalized = str(value or "").strip()
        if normalized:
            return normalized
    source_path = str(getattr(task, "source_path", "") or "").strip()
    if not source_path or urlparse(source_path).scheme or ("/" not in source_path and "\\" not in source_path):
        return None
    return source_path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].strip() or None


def _notification_target_label(ctx: RapidTaskNotificationContext, task: Any) -> str | None:
    context_label = str(ctx.target_label or "").strip()
    if context_label:
        return context_label
    target_cid = str(getattr(task, "target_cid", "") or "").strip()
    if target_cid == "0":
        return "115 默认目录"
    normalized_cid = _normalize_positive_cid(target_cid)
    if normalized_cid is None:
        return None
    target = resolve_target_dir(normalized_cid)
    return target.label if target.cid == normalized_cid else None


def _notification_provider_label(ctx: RapidTaskNotificationContext, task: Any) -> str | None:
    specs = {spec.name: spec.display_name for spec in SUPPORTED_SHARE_PROVIDERS}
    for value in (ctx.provider, getattr(task, "provider", None)):
        display_name = specs.get(str(value or "").strip())
        if display_name:
            return display_name
    return None


def _format_terminal_notification(ctx: RapidTaskNotificationContext, task: Any, *, status: str) -> str:
    titles = {
        "success": "✅ 入库完成",
        "cleaned": "✅ 入库完成",
        "failed": "❌ 入库失败",
        "cancelled": "⚠️ 入库已取消",
        "skipped": "⚠️ 未执行入库",
    }
    lines = [titles.get(status, "⚠️ 入库已结束")]
    for label, value in (
        ("文件", _notification_file_name(ctx, task)),
        ("保存到", _notification_target_label(ctx, task)),
        ("来源", _notification_provider_label(ctx, task)),
    ):
        if value:
            lines.append(f"{label}：{value}")
    if status == "failed":
        reason = str(getattr(task, "error_message", "") or "请在 /rapid → 失败任务 中查看详情").strip()
        lines.append(f"原因：{reason}")
    return redact_rapid_text("\n".join(lines))
```

Change the terminal watcher branch to preserve the existing failure controls without exposing the task ID in text:

```python
if status in _TERMINAL_STATUSES:
    await tg_send_message(
        ctx.chat_id,
        _format_terminal_notification(ctx, task, status=status),
        reply_markup=_terminal_failure_keyboard(ctx, task, status=status),
    )
    return
```

- [ ] **Step 4: Run the terminal-notification suite and verify GREEN**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_terminal_notification.py
```

Expected: PASS; terminal bodies contain no raw task ID/provider/error code, while failed-task callback data still contains the task ID.

- [ ] **Step 5: Commit the formatter behavior**

```bash
git add tg_bot/features/rapid/service.py tests/unit/test_tg_rapid_terminal_notification.py && git commit -m "feat(tg): make Rapid terminal notices readable"
```

---

### Task 2: Propagate Direct and Picker Single-File Context

**Files:**
- Modify: `tg_bot/features/rapid/handlers.py:53-79`
- Modify: `tg_bot/features/rapid/service.py:520-585`
- Test: `tests/unit/test_tg_rapid_command_url_flow.py`
- Test: `tests/unit/test_tg_rapid_terminal_notification.py`

**Interfaces:**
- Consumes: `RapidShareEntry.name`, `job.url`, `RapidTargetDir.label`, and the Task 1 `RapidTaskNotificationContext.file_name` field.
- Produces: `schedule_rapid_task_terminal_notification(chat_id, outcome, *, file_name=None)` and `schedule_rapid_task_terminal_notification_for_id(chat_id, task_id, *, provider=None, target_label=None, file_name=None)`.

- [ ] **Step 1: Add RED tests for both single-file submission paths**

Update direct-command test schedulers to accept and assert the known entry name:

```python
async def _fake_schedule(chat_id: int, outcome: service.RapidSubmitOutcome, *, file_name: str | None = None) -> None:
    assert chat_id == 1001
    assert file_name == "a.mkv"
    events.append(("schedule", outcome.task_id or ""))
```

Add a picker-selection context test without touching the dirty picker callback test file:

```python
@pytest.mark.asyncio
async def test_single_selection_watcher_keeps_provider_and_target(monkeypatch: pytest.MonkeyPatch) -> None:
    scheduled: list[tuple[int, str, str | None, str | None]] = []

    class FakeFacade:
        async def submit_selection(self, **_kwargs: Any):
            return [SimpleNamespace(task_id="task-1")]

    async def _fake_schedule(
        chat_id: int,
        task_id: str,
        *,
        provider: str | None = None,
        target_label: str | None = None,
        file_name: str | None = None,
    ) -> None:
        assert file_name is None
        scheduled.append((chat_id, task_id, provider, target_label))

    monkeypatch.setattr(service, "schedule_rapid_task_terminal_notification_for_id", _fake_schedule)
    job = SimpleNamespace(chat_id=1001, url="https://pan.quark.cn/s/qid", password=None)
    result = await service._submit_selection_and_watch(FakeFacade(), job, ["fid-1"], service.RapidTargetDir("0", "115 默认目录"))

    assert "已提交所选 1 个文件" in result
    assert scheduled == [(1001, "task-1", "quark_share", "115 默认目录")]
```

Add a scheduler-context test that records the complete context passed into the watcher:

```python
@pytest.mark.asyncio
async def test_single_task_schedulers_preserve_notification_context(monkeypatch: pytest.MonkeyPatch) -> None:
    contexts: list[service.RapidTaskNotificationContext] = []

    async def _fake_watch(ctx: service.RapidTaskNotificationContext) -> None:
        contexts.append(ctx)

    async def _fake_spawn(coro, **_kwargs: Any) -> None:
        await coro

    monkeypatch.setattr(service, "watch_rapid_task_terminal_state", _fake_watch)
    monkeypatch.setattr(service, "spawn_bg_task", _fake_spawn)

    await service.schedule_rapid_task_terminal_notification(
        1001,
        service.RapidSubmitOutcome(
            ok=True,
            task_id="task-direct",
            provider="quark_share",
            target_label="115 默认目录",
        ),
        file_name="Movie.mkv",
    )
    await service.schedule_rapid_task_terminal_notification_for_id(
        1001,
        "task-picker",
        provider="123_share",
        target_label="单次指定目录 (cid=12345)",
    )

    assert contexts == [
        service.RapidTaskNotificationContext(
            chat_id=1001,
            task_id="task-direct",
            provider="quark_share",
            target_label="115 默认目录",
            file_name="Movie.mkv",
        ),
        service.RapidTaskNotificationContext(
            chat_id=1001,
            task_id="task-picker",
            provider="123_share",
            target_label="单次指定目录 (cid=12345)",
        ),
    ]
```

- [ ] **Step 2: Run both focused suites and verify RED**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_command_url_flow.py tests/unit/test_tg_rapid_terminal_notification.py
```

Expected: FAIL with unexpected `file_name`/provider/target keyword assertions because the schedulers currently accept only task IDs or outcomes.

- [ ] **Step 3: Thread known context through the scheduler APIs**

In `handlers._probe_and_route()`, pass the probed entry name only for a true single-file listing:

```python
if outcome.ok:
    file_name = str(entries[0].name or "").strip() if single_file else None
    await schedule_rapid_task_terminal_notification(chat_id, outcome, file_name=file_name or None)
```

Extend both scheduler functions and construct the context without falling back to a raw CID label:

```python
async def schedule_rapid_task_terminal_notification(
    chat_id: int,
    outcome: RapidSubmitOutcome,
    *,
    file_name: str | None = None,
) -> None:
    if not outcome.ok or not outcome.task_id:
        return
    ctx = RapidTaskNotificationContext(
        chat_id=int(chat_id),
        task_id=str(outcome.task_id),
        provider=outcome.provider,
        target_label=outcome.target_label,
        file_name=str(file_name or "").strip() or None,
    )
    await spawn_bg_task(
        watch_rapid_task_terminal_state(ctx),
        name=f"tg_rapid_watch:{ctx.task_id}",
        domain="tg_rapid",
        action="watch_terminal",
        task_id=ctx.task_id,
        chat_id=ctx.chat_id,
    )


async def schedule_rapid_task_terminal_notification_for_id(
    chat_id: int,
    task_id: str,
    *,
    provider: str | None = None,
    target_label: str | None = None,
    file_name: str | None = None,
) -> None:
    tid = str(task_id or "").strip()
    if not tid:
        return
    ctx = RapidTaskNotificationContext(
        chat_id=int(chat_id),
        task_id=tid,
        provider=str(provider or "").strip() or None,
        target_label=str(target_label or "").strip() or None,
        file_name=str(file_name or "").strip() or None,
    )
    await spawn_bg_task(
        watch_rapid_task_terminal_state(ctx),
        name=f"tg_rapid_watch:{ctx.task_id}",
        domain="tg_rapid",
        action="watch_terminal",
        task_id=ctx.task_id,
        chat_id=ctx.chat_id,
    )
```

For picker single-file submissions, pass only values proven by the live picker job and target:

```python
if len(task_ids) == 1:
    await schedule_rapid_task_terminal_notification_for_id(
        job.chat_id,
        task_ids[0],
        provider=detect_supported_provider(job.url, explicit=True),
        target_label=target.label,
    )
```

ID-only retry/confirm calls remain source compatible because all new context arguments are keyword-only and optional; their watcher recovers filename and destination from persisted task fields and omits an unprovable source.

- [ ] **Step 4: Run the focused suites and verify GREEN**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_command_url_flow.py tests/unit/test_tg_rapid_terminal_notification.py
```

Expected: PASS with direct `a.mkv` propagation, picker `quark_share`/`115 默认目录` propagation, and ID-only recovery coverage.

- [ ] **Step 5: Commit the context propagation**

```bash
git add tg_bot/features/rapid/handlers.py tg_bot/features/rapid/service.py tests/unit/test_tg_rapid_command_url_flow.py tests/unit/test_tg_rapid_terminal_notification.py && git commit -m "fix(tg): preserve Rapid notification context"
```

---

### Task 3: Verify Rapid Telegram Regression Surface and Clean Transients

**Files:**
- Verify: `tg_bot/features/rapid/service.py`
- Verify: `tg_bot/features/rapid/handlers.py`
- Verify: `tests/unit/test_tg_rapid_terminal_notification.py`
- Verify: `tests/unit/test_tg_rapid_command_url_flow.py`

**Interfaces:**
- Consumes: all Task 1 and Task 2 behavior.
- Produces: fresh focused, full TG Rapid, lint, diff, and clean-tree evidence.

- [ ] **Step 1: Run the complete TG Rapid unit-test slice**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_callbacks_config.py tests/unit/test_tg_rapid_command_url_flow.py tests/unit/test_tg_rapid_error_hints.py tests/unit/test_tg_rapid_feature_loading.py tests/unit/test_tg_rapid_pick_jobs.py tests/unit/test_tg_rapid_picker_callbacks.py tests/unit/test_tg_rapid_picker_view.py tests/unit/test_tg_rapid_submit_service.py tests/unit/test_tg_rapid_terminal_notification.py
```

Expected: PASS. This includes existing user changes in picker callback behavior without modifying or staging them.

- [ ] **Step 2: Run Ruff on the changed Python files**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache tg_bot/features/rapid/service.py tg_bot/features/rapid/handlers.py tests/unit/test_tg_rapid_terminal_notification.py tests/unit/test_tg_rapid_command_url_flow.py
```

Expected: `All checks passed!`

- [ ] **Step 3: Check formatting without rewriting unrelated code**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check --no-cache tg_bot/features/rapid/service.py tg_bot/features/rapid/handlers.py tests/unit/test_tg_rapid_terminal_notification.py tests/unit/test_tg_rapid_command_url_flow.py
```

Expected: all four files already formatted.

- [ ] **Step 4: Remove test transients using the project cleaner**

```bash
npm run clean
```

Expected: generated test/cache transients are removed; tracked user files are untouched.

- [ ] **Step 5: Inspect the final scope**

```bash
git diff --check && git status --short
```

Expected: no whitespace errors; only the intended Rapid notification files plus pre-existing user changes remain modified.
