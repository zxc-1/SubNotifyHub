# TG Rapid Menu Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Telegram `/rapid` first-level menu, command, callbacks, and URL handler that submit supported share links to the existing Netdisk Rapid facade.

**Architecture:** Implement a focused `tg_bot.features.rapid` slice with lazy package facade, UI rendering helpers, runtime/facade locator, provider matching, command/url handlers, and callback dispatch. Keep existing URL type router stable: direct 115 shares stay in `share_urls`, offline links stay in `offline_urls`, and Rapid only consumes supported `http_other_urls` unless `/rapid <url>` is explicit. Use the in-process `NetdiskRapidFacade` keyword-only methods and conservative `RapidOptions` defaults.

**Tech Stack:** Python 3.12, pytest, existing TG feature registry, existing Netdisk Rapid facade/options/models.

## Global Constraints

- Main menu button text is exactly `⚡ /rapid 秒传任务`.
- Add `"tg_bot.features.rapid"` to default `TG_BOT_FEATURES`.
- Add callback prefix `CBPrefix.RAPID = "rapid:"`.
- `/rapid` without arguments opens the Rapid menu; `/rapid <分享链接>` creates one `share_url` task.
- Direct non-115 supported shares are consumed from `http_other_urls`; direct 115 shares remain in the existing `/link` share flow.
- `magnet` / `ed2k` / `ftp` / offline HTTP stay in `/lixian` flow; HDHive and telegra are not consumed by Rapid.
- Task submission calls `facade.submit_share(raw_url=..., password=..., target_cid=..., target_type="115_normal", options=RapidOptions(allow_hybrid_hash=False, allow_upload_fallback=False))` with keyword-only arguments.
- `dir=<cid>` or `dir:<cid>` overrides target CID; otherwise use `CLOUD115_DIR_MODE` / `CLOUD115_TARGET_WP_PATH_ID` and default CID `0`.
- TG never displays cookies, OpenList tokens, bearer tokens, 115 open tokens, or raw download links.
- Do not implement bulk retry/cancel in the first version.

---

### Task 1: Feature Loading and Main Menu Entry

**Files:**
- Modify: `settings/tg.py`
- Modify: `tg_bot/callbacks/prefixes.py`
- Modify: `tg_bot/common/menu.py`
- Modify: `tg_bot/features/mediahelp/handlers.py`
- Create: `tg_bot/features/rapid/__init__.py`
- Create: `tg_bot/features/rapid/callbacks.py`
- Create: `tg_bot/features/rapid/handlers.py`
- Create: `tg_bot/features/rapid/views.py`
- Test: `tests/unit/test_tg_rapid_feature_loading.py`

**Interfaces:**
- Produces: `tg_bot.features.rapid.register_commands(reg, *, chat_id, user_id, chat_type, args, arg_text)`.
- Produces: `tg_bot.features.rapid.register_callbacks(reg)`.
- Produces: `tg_bot.features.rapid.register_url_handlers(reg)`.
- Produces: `tg_bot.features.rapid.send_rapid_menu(chat_id: int, user_id: int, *, edit_message_id: int | None = None) -> None`.
- Produces: `tg_bot.features.rapid.process_rapid_callback(cb: dict[str, object]) -> None`.

- [x] **Step 1: Write RED tests**

Add tests asserting default features include rapid, command routes expose `rapid`, callback routes include prefix `rapid:`, URL handlers include `rapid_share_url`, `_kb_main()` contains the exact main menu button, and `tgm:go:rapid` delegates to `send_rapid_menu`.

- [x] **Step 2: Run RED**

Run: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_feature_loading.py`
Expected: FAIL because `tg_bot.features.rapid` and `CBPrefix.RAPID` do not exist and menu lacks the button.

- [x] **Step 3: Implement minimal GREEN**

Create the package with lazy imports. Add prefix/settings/menu entry. Add `go:rapid` branch in mediahelp menu handler. Stub menu/callback/url registration without task submission yet.

- [x] **Step 4: Verify GREEN**

Run the same pytest command; expected PASS.

### Task 2: Submission Service, Directory Resolution, Provider Matching, Redaction

**Files:**
- Create/modify: `tg_bot/features/rapid/service.py`
- Modify: `tg_bot/features/rapid/handlers.py`
- Modify: `tg_bot/features/rapid/views.py`
- Test: `tests/unit/test_tg_rapid_submit_service.py`
- Test: `tests/unit/tg_bot/test_parser_corpus.py`

**Interfaces:**
- Produces: `is_supported_rapid_share_url(url: str, *, explicit: bool = False) -> bool`.
- Produces: `detect_supported_provider(url: str, *, explicit: bool = False) -> str | None`.
- Produces: `resolve_target_dir(override_cid: str | int | None = None) -> RapidTargetDir`.
- Produces: `submit_rapid_share(raw_url: str, *, facade: object | None = None, target_cid: str | None = None) -> RapidSubmitResult`.
- Produces: `redact_rapid_text(value: object) -> str`.

- [x] **Step 1: Write RED tests**

Test supported providers, explicit 115 handling, `dir=` override/default directory behavior, keyword-only `submit_share` call with `RapidOptions`, runtime-unavailable error, and redaction of cookie/token/URL values.

- [x] **Step 2: Run RED**

Run: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_submit_service.py tests/unit/tg_bot/test_parser_corpus.py`
Expected: FAIL because service functions do not exist and parser lacks rapid provider corpus cases.

- [x] **Step 3: Implement GREEN**

Implement provider host mapping, directory label/CID helper, in-process facade locator with an override seam for tests, keyword-only submit call, concise result/error dataclasses, and redaction wrapper.

- [x] **Step 4: Verify GREEN**

Run the same pytest command; expected PASS.

### Task 3: Command and URL Handler Flows

**Files:**
- Modify: `tg_bot/features/rapid/handlers.py`
- Modify: `tg_bot/features/rapid/__init__.py`
- Test: `tests/unit/test_tg_rapid_command_url_flow.py`

**Interfaces:**
- Consumes Task 2 `submit_rapid_share`, `detect_supported_provider`, `resolve_target_dir`.
- Produces `/rapid` command behavior and `rapid_share_url` URL handler consume semantics.

- [x] **Step 1: Write RED tests**

Test `/rapid` without args sends menu, `/rapid <quark>` creates a task message, explicit `/rapid <115>` creates a task, direct quark URL handler consumes and sends task message, direct 115 URL handler does not match, unsupported URL does not match, and runtime unavailable sends a Chinese error without secrets.

- [x] **Step 2: Run RED**

Run: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_command_url_flow.py`
Expected: FAIL until handlers are implemented.

- [x] **Step 3: Implement GREEN**

Wire command and URL handler functions to service helpers and `ports.tg_bot_api.tg_send_message`.

- [x] **Step 4: Verify GREEN**

Run the same pytest command; expected PASS.

### Task 4: Menu Callbacks, Lists, Details, Retry/Cancel, Config Check

**Files:**
- Modify: `tg_bot/features/rapid/callbacks.py`
- Modify: `tg_bot/features/rapid/views.py`
- Modify: `tg_bot/features/rapid/service.py`
- Test: `tests/unit/test_tg_rapid_callbacks_config.py`

**Interfaces:**
- Produces callback actions `rapid:new`, `rapid:list:<status>`, `rapid:failed`, `rapid:detail:<task_id>`, `rapid:retry:<task_id>`, `rapid:cancel:<task_id>`, `rapid:dir`, `rapid:config`, `rapid:help`.

- [x] **Step 1: Write RED tests**

Test menu keyboard actions, list status filters, failed list shortcut, retry/cancel facade methods, config check text with sensitive values hidden, and no bulk retry/cancel buttons.

- [x] **Step 2: Run RED**

Run: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_callbacks_config.py`
Expected: FAIL until callbacks/views are implemented.

- [x] **Step 3: Implement GREEN**

Add callback parser/dispatcher, view renderers, facade list/get/retry/cancel wrappers, config summary, and existing Cloud115 dir browser delegation for target directory action.

- [x] **Step 4: Verify GREEN**

Run the same pytest command; expected PASS.

### Task 5: Regression and Cleanup

**Files:**
- No new implementation unless regressions reveal a Task 1-4 gap.

- [x] **Step 1: Run full targeted TG rapid suite**

Run: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_feature_loading.py tests/unit/test_tg_rapid_submit_service.py tests/unit/test_tg_rapid_command_url_flow.py tests/unit/test_tg_rapid_callbacks_config.py tests/unit/tg_bot/test_parser_corpus.py tests/unit/test_feature_registry_r1_policy_contract.py tests/unit/test_url_handler_registry_r1_policy_contract.py`
Expected: PASS.

- [x] **Step 2: Run lint and diff checks**

Run: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache tg_bot/features/rapid tg_bot/common/menu.py tg_bot/features/mediahelp/handlers.py settings/tg.py tg_bot/callbacks/prefixes.py tests/unit/test_tg_rapid_feature_loading.py tests/unit/test_tg_rapid_submit_service.py tests/unit/test_tg_rapid_command_url_flow.py tests/unit/test_tg_rapid_callbacks_config.py tests/unit/tg_bot/test_parser_corpus.py`
Expected: PASS.

- [x] **Step 3: Clean transients**

Run: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python3.12 -m tools.check_tree_clean --mode transients --fix`
Expected: only transient cache files removed if any.

### Task 6: Terminal Task Notification Back to Telegram

**Files:**
- Modify: `tg_bot/features/rapid/service.py`
- Modify: `tg_bot/features/rapid/handlers.py`
- Test: `tests/unit/test_tg_rapid_terminal_notification.py`
- Re-run: `tests/unit/test_tg_rapid_command_url_flow.py`
- Re-run: `tests/unit/test_tg_rapid_callbacks_config.py`

**Interfaces:**
- Produces: `RapidTaskNotificationContext(chat_id: int, task_id: str, provider: str | None = None, target_label: str | None = None)`.
- Produces: `watch_rapid_task_terminal_state(ctx: RapidTaskNotificationContext, *, facade: object | None = None, poll_interval: float = 3.0, timeout_seconds: float = 1800.0) -> None`.
- Produces: `schedule_rapid_task_terminal_notification(chat_id: int, outcome: RapidSubmitOutcome) -> Awaitable[None]`.
- Consumes: `NetdiskRapidFacade.get_task(task_id) -> RapidTaskView`.
- Consumes: `tg_bot.common.bg_tasks.spawn_bg_task(...)`.
- Consumes: `ports.tg_bot_api.tg_send_message(...)`.

- [x] **Step 1: Write RED tests**

Add `tests/unit/test_tg_rapid_terminal_notification.py` with these tests:

```python
@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_sends_success_receipt(monkeypatch):
    sent = []

    class FakeFacade:
        def __init__(self):
            self.calls = 0

        async def get_task(self, task_id):
            self.calls += 1
            status = "success" if self.calls >= 2 else "rapiding"
            return SimpleNamespace(task_id=task_id, status=status, provider="quark_share", error_code=None, error_message=None)

    async def fake_send(chat_id, text, **kwargs):
        sent.append((chat_id, text))

    monkeypatch.setattr(service, "tg_send_message", fake_send)
    monkeypatch.setattr(service.asyncio, "sleep", AsyncMock())

    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-1", provider="quark_share", target_label="115 默认目录"),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert sent == [(1001, "✅ 秒传成功\n来源：quark_share\n目标：115 默认目录\n任务：task-1")]
```

Add analogous tests for failed/cancelled terminal states, timeout without notification, and `schedule_rapid_task_terminal_notification()` only scheduling when `outcome.ok is True` and `task_id` is non-empty.

- [x] **Step 2: Run RED**

Run: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_terminal_notification.py`
Expected: FAIL because the watcher/context/scheduler functions do not exist.

- [x] **Step 3: Implement GREEN**

In `tg_bot/features/rapid/service.py`, add a small watcher:

- Terminal statuses are `success`, `failed`, `cancelled`, `skipped`, `cleaned`.
- Running statuses continue polling.
- On `success`, send:

```text
✅ 秒传成功
来源：<provider>
目标：<target_label>
任务：<task_id>
```

- On `failed`, send:

```text
❌ 秒传失败
来源：<provider>
目标：<target_label>
任务：<task_id>
错误码：<error_code>
原因：<redacted error_message>
```

- On `cancelled` / `skipped` / `cleaned`, send:

```text
⚠️ 秒传任务已结束
状态：<status>
来源：<provider>
目标：<target_label>
任务：<task_id>
```

- Do not send raw source URLs, cookies, tokens, OpenList token, bearer token, or raw download links.
- Do not notify for timeout or missing facade; log/return silently through the existing background task wrapper.
- `schedule_rapid_task_terminal_notification()` uses `spawn_bg_task(...)` with name `tg_rapid_watch:<task_id>`.

In `tg_bot/features/rapid/handlers.py`, after sending the existing “已创建秒传任务” response for a successful outcome, call:

```python
await schedule_rapid_task_terminal_notification(chat_id, outcome)
```

Do not delay the immediate create-task receipt.

- [x] **Step 4: Verify GREEN**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_terminal_notification.py tests/unit/test_tg_rapid_command_url_flow.py tests/unit/test_tg_rapid_callbacks_config.py
```

Expected: PASS.

- [x] **Step 5: Review-fix RED coverage for create receipt ordering**

Extend `tests/unit/test_tg_rapid_command_url_flow.py` so both task creation paths prove that Telegram receives the immediate “已创建秒传任务” receipt before the background terminal watcher is scheduled.

For `/rapid <share>` command path, replace separate `sent` / `scheduled` order assertions with one event stream:

```python
events: list[tuple[str, str]] = []

async def _fake_send(chat_id: int, text: str, **_kwargs: Any) -> None:
    assert chat_id == 1001
    events.append(("send", text))

async def _fake_schedule(chat_id: int, outcome: service.RapidSubmitOutcome) -> None:
    assert chat_id == 1001
    events.append(("schedule", outcome.task_id or ""))

...
assert events[0][0] == "send"
assert "⚡ 已创建秒传任务" in events[0][1]
assert events[1] == ("schedule", "netdisk-rapid-1")
```

For the direct URL handler path, monkeypatch `handlers.schedule_rapid_task_terminal_notification` and assert the same ordering:

```python
events: list[tuple[str, str]] = []

async def _fake_send(chat_id: int, text: str, **_kwargs: Any) -> None:
    assert chat_id == 1001
    events.append(("send", text))

async def _fake_schedule(chat_id: int, outcome: service.RapidSubmitOutcome) -> None:
    assert chat_id == 1001
    events.append(("schedule", outcome.task_id or ""))

...
assert consumed is True
assert events[0][0] == "send"
assert "⚡ 已创建秒传任务" in events[0][1]
assert events[1] == ("schedule", "task-q")
```

Run the two focused tests:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_command_url_flow.py::test_rapid_command_with_share_creates_task tests/unit/test_tg_rapid_command_url_flow.py::test_rapid_url_handler_consumes_supported_non_115_share_and_creates_task
```

Expected: FAIL before the URL handler schedule assertion exists or before ordering is preserved; PASS after the handler keeps `tg_send_message(...)` before `schedule_rapid_task_terminal_notification(...)`.

- [x] **Step 6: Regression and lint**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_feature_loading.py tests/unit/test_tg_rapid_submit_service.py tests/unit/test_tg_rapid_command_url_flow.py tests/unit/test_tg_rapid_callbacks_config.py tests/unit/test_tg_rapid_terminal_notification.py tests/unit/tg_bot/test_parser_corpus.py tests/unit/test_bootstrap_netdisk_rapid_lifecycle.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache tg_bot/features/rapid tests/unit/test_tg_rapid_*.py tests/unit/test_bootstrap_netdisk_rapid_lifecycle.py tests/unit/tg_bot/test_parser_corpus.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check --no-cache tg_bot/features/rapid tests/unit/test_tg_rapid_*.py tests/unit/test_bootstrap_netdisk_rapid_lifecycle.py tests/unit/tg_bot/test_parser_corpus.py
```

Expected: PASS.

Progress:
- 2026-07-05: Task 6 watcher/context/scheduler implemented with RED/GREEN in `tests/unit/test_tg_rapid_terminal_notification.py`; terminal notification suite currently `9 passed`.
- 2026-07-05: Review-fix coverage added for `/rapid <share>` and direct URL task creation paths; focused handler ordering tests passed (`2 passed`).
- 2026-07-05: Final Task 6 regression passed: terminal/command/callback tests, broader TG rapid routing/lifecycle suite, netdisk rapid task tests, full `ruff check`, full `ruff format --check`, transient cleanup, and `git diff --check`.
