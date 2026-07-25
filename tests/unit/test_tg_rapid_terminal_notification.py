from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from tg_bot.features.rapid import service


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_sends_success_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[int, str]] = []

    class FakeFacade:
        def __init__(self) -> None:
            self.calls = 0

        async def get_task(self, task_id: str):
            self.calls += 1
            status = "success" if self.calls >= 2 else "rapiding"
            return SimpleNamespace(task_id=task_id, status=status, provider="quark_share", error_code=None, error_message=None)

    async def _fake_send(chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append((chat_id, text))

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)
    monkeypatch.setattr(service.asyncio, "sleep", AsyncMock())

    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(
            chat_id=1001,
            task_id="task-1",
            provider="quark_share",
            target_label="115 默认目录",
        ),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert sent == [(1001, "✅ 秒传成功\n来源：quark_share\n目标：115 默认目录\n任务：task-1")]


def test_move_confirmation_uses_one_plain_language_message() -> None:
    task = SimpleNamespace(
        task_id="task-1",
        status="awaiting_confirmation",
        pending_reason="openlist_move",
        pending_name="Movie.mkv",
        total_bytes=2_111_126_885,
        provider="quark_share",
        error_code=None,
        error_message=None,
    )

    text, keyboard = service._format_confirmation_prompt(
        service.RapidTaskNotificationContext(
            chat_id=1001,
            task_id="task-1",
            provider="quark_share",
            target_label="115 默认目录",
        ),
        task,
    )

    assert text == "⏸ 等待确认\n文件：Movie.mkv\n确认后开始移动到 115"
    assert "OpenList" not in text
    assert "task-1" not in text
    buttons = keyboard["inline_keyboard"][0]
    assert [button["text"] for button in buttons] == ["✅ 确认移动", "❌ 取消"]


def test_move_success_notification_only_says_completed() -> None:
    task = SimpleNamespace(
        task_id="task-1",
        status="success",
        transfer_mode="openlist_move",
        provider="quark_share",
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

    assert text == "✅ 已完成"


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_redacts_success_dynamic_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    class FakeFacade:
        async def get_task(self, task_id: str):
            return SimpleNamespace(
                task_id=f"{task_id}?token=ctx-secret",
                status="success",
                provider="Bearer provider-secret",
                error_code=None,
                error_message=None,
            )

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)

    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(
            chat_id=1001,
            task_id="task-1",
            provider="Bearer context-provider",
            target_label="target Cookie: UID=secret https://download.example/a",
        ),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert sent
    assert "provider-secret" not in sent[0]
    assert "UID=secret" not in sent[0]
    assert "ctx-secret" not in sent[0]
    assert "download.example" not in sent[0]
    assert "[REDACTED" in sent[0]


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_sends_failed_receipt_with_redaction(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    class FakeFacade:
        async def get_task(self, task_id: str):
            return SimpleNamespace(
                task_id=task_id,
                status="failed",
                provider="baidu_share",
                error_code="TARGET_RAPID_MISS",
                error_message="Bearer secret-token https://download.example/a?token=secret",
            )

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)

    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(
            chat_id=1001,
            task_id="task-failed",
            provider="baidu_share",
            target_label="单次指定目录 (cid=12345)",
        ),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert sent
    assert sent[0].startswith("❌ 秒传失败")
    assert "错误码：TARGET_RAPID_MISS" in sent[0]
    assert "secret-token" not in sent[0]
    assert "download.example" not in sent[0]


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_sends_cancelled_terminal_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    class FakeFacade:
        async def get_task(self, task_id: str):
            return SimpleNamespace(task_id=task_id, status="cancelled", provider="uc_share", error_code=None, error_message=None)

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)

    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-cancelled", provider="uc_share", target_label="115 默认目录"),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert sent == ["⚠️ 秒传任务已结束\n状态：cancelled\n来源：uc_share\n目标：115 默认目录\n任务：task-cancelled"]


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_redacts_cancelled_dynamic_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    class FakeFacade:
        async def get_task(self, task_id: str):
            return SimpleNamespace(
                task_id=f"{task_id}?token=ctx-secret",
                status="cancelled",
                provider="Bearer provider-secret",
                error_code=None,
                error_message=None,
            )

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)

    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(
            chat_id=1001,
            task_id="task-cancelled",
            provider="Bearer context-provider",
            target_label="target Cookie: UID=secret https://download.example/a",
        ),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert sent
    assert "provider-secret" not in sent[0]
    assert "UID=secret" not in sent[0]
    assert "ctx-secret" not in sent[0]
    assert "download.example" not in sent[0]


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_missing_facade_does_not_notify(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    monkeypatch.setattr(service, "get_rapid_facade", lambda: None)

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)

    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-running", provider="quark_share", target_label="115 默认目录"),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert sent == []


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_running_then_timeout_without_notification(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    sleep_calls: list[float] = []

    class FakeLoop:
        def __init__(self) -> None:
            self.now = 0.0

        def time(self) -> float:
            self.now += 0.6
            return self.now

    class FakeFacade:
        async def get_task(self, task_id: str):
            return SimpleNamespace(task_id=task_id, status="rapiding", provider="quark_share", error_code=None, error_message=None)

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    async def _fake_sleep(value: float) -> None:
        sleep_calls.append(value)

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)
    monkeypatch.setattr(service.asyncio, "get_running_loop", lambda: FakeLoop())
    monkeypatch.setattr(service.asyncio, "sleep", _fake_sleep)

    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-running", provider="quark_share", target_label="115 默认目录"),
        facade=FakeFacade(),
        poll_interval=0.1,
        timeout_seconds=1,
    )

    assert sent == []
    assert sleep_calls == [0.1]


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_get_task_exception_is_not_silenced() -> None:
    class FakeFacade:
        async def get_task(self, _task_id: str):
            raise RuntimeError("store unavailable")

    with pytest.raises(RuntimeError, match="store unavailable"):
        await service.watch_rapid_task_terminal_state(
            service.RapidTaskNotificationContext(chat_id=1001, task_id="task-error", provider="quark_share", target_label="115 默认目录"),
            facade=FakeFacade(),
            poll_interval=0,
            timeout_seconds=10,
        )


@pytest.mark.asyncio
async def test_schedule_rapid_task_terminal_notification_only_for_successful_task(monkeypatch: pytest.MonkeyPatch) -> None:
    scheduled: list[tuple[str, str, str]] = []

    async def _fake_spawn(coro, *, name: str, domain: str, action: str, **_kwargs: Any) -> None:
        scheduled.append((name, domain, action))
        coro.close()

    monkeypatch.setattr(service, "spawn_bg_task", _fake_spawn, raising=False)

    await service.schedule_rapid_task_terminal_notification(
        1001,
        service.RapidSubmitOutcome(ok=False, task_id="task-failed-to-create"),
    )
    await service.schedule_rapid_task_terminal_notification(
        1001,
        service.RapidSubmitOutcome(ok=True, task_id=""),
    )
    await service.schedule_rapid_task_terminal_notification(
        1001,
        service.RapidSubmitOutcome(ok=True, task_id="task-1", provider="quark_share", target_label="115 默认目录"),
    )

    assert scheduled == [("tg_rapid_watch:task-1", "tg_rapid", "watch_terminal")]


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_pushes_oversize_confirmation_keyboard(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, dict[str, Any] | None]] = []

    class FakeFacade:
        def __init__(self) -> None:
            self.calls = 0

        async def get_task(self, task_id: str):
            self.calls += 1
            status = "awaiting_confirmation" if self.calls >= 2 else "hashing"
            return SimpleNamespace(
                task_id=task_id,
                status=status,
                provider="quark_share",
                pending_reason="oversize",
                pending_name="big.mkv",
                total_bytes=18 * 1024 * 1024 * 1024,
                error_code=None,
                error_message=None,
            )

    async def _fake_send(_chat_id: int, text: str, reply_markup: dict[str, Any] | None = None, **_kwargs: Any) -> None:
        sent.append((text, reply_markup))

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)
    monkeypatch.setattr(service.asyncio, "sleep", AsyncMock())

    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-oversize", provider="quark_share", target_label="115 默认目录"),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert len(sent) == 1
    text, keyboard = sent[0]
    assert "超过确认阈值" in text
    assert keyboard is not None
    buttons = keyboard["inline_keyboard"][0]
    assert buttons[0]["callback_data"].endswith("confirm:task-oversize")
    assert buttons[1]["callback_data"].endswith("cancel:task-oversize")


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_pushes_upload_fallback_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, dict[str, Any] | None]] = []

    class FakeFacade:
        async def get_task(self, task_id: str):
            return SimpleNamespace(
                task_id=task_id,
                status="awaiting_confirmation",
                provider="baidu_share",
                pending_reason="upload_fallback",
                pending_name="movie.mkv",
                total_bytes=5 * 1024 * 1024 * 1024,
                error_code=None,
                error_message=None,
            )

    async def _fake_send(_chat_id: int, text: str, reply_markup: dict[str, Any] | None = None, **_kwargs: Any) -> None:
        sent.append((text, reply_markup))

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)
    monkeypatch.setattr(service.asyncio, "sleep", AsyncMock())

    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-ufb", provider="baidu_share", target_label="115 默认目录"),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert len(sent) == 1
    text, keyboard = sent[0]
    assert "真实上传" in text
    assert keyboard["inline_keyboard"][0][0]["callback_data"].endswith("confirm:task-ufb")


@pytest.mark.asyncio
async def test_watch_rapid_batch_terminal_state_sends_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    class FakeFacade:
        def __init__(self) -> None:
            self.calls = 0

        async def get_batch(self, batch_id: str):
            self.calls += 1
            status = "partial_success" if self.calls >= 2 else "running"
            return SimpleNamespace(
                batch_id=batch_id,
                status=status,
                total_count=3,
                success_count=2,
                failed_count=1,
                skipped_count=0,
                cancelled_count=0,
            )

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)
    monkeypatch.setattr(service.asyncio, "sleep", AsyncMock())

    await service.watch_rapid_batch_terminal_state(
        service.RapidBatchNotificationContext(chat_id=1001, batch_id="batch-1", target_label="115 默认目录"),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert len(sent) == 1
    assert "部分成功" in sent[0]
    assert "共 3 · 成功 2 · 失败 1" in sent[0]
    assert "失败 1" in sent[0]


@pytest.mark.asyncio
async def test_watch_rapid_batch_terminal_state_running_then_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    sleep_calls: list[float] = []

    class FakeLoop:
        def __init__(self) -> None:
            self.now = 0.0

        def time(self) -> float:
            self.now += 0.6
            return self.now

    class FakeFacade:
        async def get_batch(self, batch_id: str):
            return SimpleNamespace(batch_id=batch_id, status="running", total_count=2, success_count=0, failed_count=0, skipped_count=0, cancelled_count=0)

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    async def _fake_sleep(value: float) -> None:
        sleep_calls.append(value)

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)
    monkeypatch.setattr(service.asyncio, "get_running_loop", lambda: FakeLoop())
    monkeypatch.setattr(service.asyncio, "sleep", _fake_sleep)

    await service.watch_rapid_batch_terminal_state(
        service.RapidBatchNotificationContext(chat_id=1001, batch_id="batch-run", target_label="115 默认目录"),
        facade=FakeFacade(),
        poll_interval=0.1,
        timeout_seconds=1,
    )

    assert sent == []
    assert sleep_calls == [0.1]


@pytest.mark.asyncio
async def test_schedule_rapid_batch_terminal_notification_spawns_watcher(monkeypatch: pytest.MonkeyPatch) -> None:
    scheduled: list[tuple[str, str, str]] = []

    async def _fake_spawn(coro, *, name: str, domain: str, action: str, **_kwargs: Any) -> None:
        scheduled.append((name, domain, action))
        coro.close()

    monkeypatch.setattr(service, "spawn_bg_task", _fake_spawn, raising=False)

    await service.schedule_rapid_batch_terminal_notification(1001, "", target_label="x")
    await service.schedule_rapid_batch_terminal_notification(1001, "batch-9", target_label="115 默认目录")

    assert scheduled == [("tg_rapid_batch_watch:batch-9", "tg_rapid", "watch_batch_terminal")]


@pytest.mark.asyncio
async def test_confirm_rapid_task_delegates_to_facade_confirm(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeFacade:
        def __init__(self) -> None:
            self.confirmed: list[str] = []

        async def confirm_task(self, task_id: str):
            self.confirmed.append(task_id)
            return SimpleNamespace(task_id=task_id, status="pending")

    facade = FakeFacade()
    outcome = await service.confirm_rapid_task("task-1", facade=facade)

    assert outcome.ok is True
    assert outcome.task_id == "task-1"
    assert facade.confirmed == ["task-1"]


@pytest.mark.asyncio
async def test_watch_rapid_multi_task_sends_single_aggregated_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    """多文件（bridge 整目录/多选）全部到终态后只推一条汇总，失败按错误码分组，而非逐 task 刷屏。"""
    sent: list[tuple[int, str]] = []

    class FakeFacade:
        def __init__(self) -> None:
            self._states = {
                "task-a": "failed",
                "task-b": "failed",
                "task-c": "failed",
                "task-d": "success",
            }
            self._codes = {
                "task-a": "TARGET_RAPID_MISS",
                "task-b": "TARGET_RAPID_MISS",
                "task-c": "SOURCE_HYBRID_SIZE_LIMIT",
            }

        async def get_task(self, task_id: str):
            status = self._states[task_id]
            return SimpleNamespace(
                task_id=task_id,
                status=status,
                provider="quark_share",
                error_code=self._codes.get(task_id),
                error_message=None,
            )

    async def _fake_send(chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append((chat_id, text))

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)
    monkeypatch.setattr(service.asyncio, "sleep", AsyncMock())

    await service.watch_rapid_multi_task_terminal_state(
        service.RapidMultiTaskNotificationContext(
            chat_id=1001,
            task_ids=("task-a", "task-b", "task-c", "task-d"),
            target_label="115 默认目录",
        ),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert len(sent) == 1
    chat_id, text = sent[0]
    assert chat_id == 1001
    assert text.startswith("⚠️ 批量秒传部分成功")
    assert "共 4 · 成功 1 · 失败 3" in text
    assert "· TARGET_RAPID_MISS ×2" in text
    assert "· SOURCE_HYBRID_SIZE_LIMIT ×1" in text
    assert "失败项可在 /rapid → 失败任务 中逐个重试。" in text


@pytest.mark.asyncio
async def test_watch_rapid_multi_task_all_failed_header(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[int, str]] = []

    class FakeFacade:
        async def get_task(self, task_id: str):
            return SimpleNamespace(
                task_id=task_id,
                status="failed",
                provider="quark_share",
                error_code="TARGET_RAPID_MISS",
                error_message=None,
            )

    async def _fake_send(chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append((chat_id, text))

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)
    monkeypatch.setattr(service.asyncio, "sleep", AsyncMock())

    await service.watch_rapid_multi_task_terminal_state(
        service.RapidMultiTaskNotificationContext(
            chat_id=1001,
            task_ids=("task-a", "task-b"),
            target_label="115 默认目录",
        ),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert len(sent) == 1
    _chat_id, text = sent[0]
    assert text.startswith("❌ 批量秒传失败")
    assert "共 2 · 成功 0 · 失败 2" in text
    assert "· TARGET_RAPID_MISS ×2" in text


@pytest.mark.asyncio
async def test_watch_rapid_multi_task_timeout_reports_pending(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[int, str]] = []

    class FakeFacade:
        async def get_task(self, task_id: str):
            if task_id == "task-done":
                return SimpleNamespace(task_id=task_id, status="success", provider="quark_share", error_code=None, error_message=None)
            return SimpleNamespace(task_id=task_id, status="rapiding", provider="quark_share", error_code=None, error_message=None)

    async def _fake_send(chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append((chat_id, text))

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)
    monkeypatch.setattr(service.asyncio, "sleep", AsyncMock())

    await service.watch_rapid_multi_task_terminal_state(
        service.RapidMultiTaskNotificationContext(
            chat_id=1001,
            task_ids=("task-done", "task-stuck"),
            target_label="115 默认目录",
        ),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=0.0001,
    )

    assert len(sent) == 1
    _chat_id, text = sent[0]
    assert text.startswith("⚠️ 批量秒传部分完成（仍有进行中）")
    assert "进行中 1" in text


@pytest.mark.asyncio
async def test_schedule_rapid_multi_task_terminal_notification_spawns_single_watcher(monkeypatch: pytest.MonkeyPatch) -> None:
    scheduled: list[tuple[str, str, str]] = []

    async def _fake_spawn(coro, *, name: str, domain: str, action: str, **_kwargs: Any) -> None:
        scheduled.append((name, domain, action))
        coro.close()

    monkeypatch.setattr(service, "spawn_bg_task", _fake_spawn, raising=False)

    await service.schedule_rapid_multi_task_terminal_notification(1001, [], target_label="x")
    await service.schedule_rapid_multi_task_terminal_notification(1001, ["task-a", "task-b"], target_label="115 默认目录")

    assert scheduled == [("tg_rapid_multi_watch:task-a", "tg_rapid", "watch_multi_terminal")]
