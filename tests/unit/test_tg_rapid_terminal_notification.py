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
