from __future__ import annotations

from typing import Any

import pytest

from tg_bot.features import rapid
from tg_bot.features.rapid import handlers, service


@pytest.mark.asyncio
async def test_rapid_command_without_args_opens_menu(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int, int | None]] = []

    async def _fake_send_menu(chat_id: int, user_id: int, *, edit_message_id: int | None = None) -> None:
        calls.append((chat_id, user_id, edit_message_id))

    monkeypatch.setattr(handlers, "send_rapid_menu", _fake_send_menu)

    await handlers.handle_rapid_command(chat_id=1001, user_id=2002, arg_text="")

    assert calls == [(1001, 2002, None)]


@pytest.mark.asyncio
async def test_rapid_command_with_share_creates_task(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[str, str]] = []
    submitted: list[str] = []

    async def _fake_send(chat_id: int, text: str, **_kwargs: Any) -> None:
        assert chat_id == 1001
        events.append(("send", text))

    async def _fake_submit(raw_url: str, **kwargs: Any) -> service.RapidSubmitOutcome:
        submitted.append(raw_url)
        assert kwargs == {"target_cid": "12345"}
        return service.RapidSubmitOutcome(
            ok=True,
            provider="quark_share",
            target_cid="12345",
            target_label="单次指定目录 (cid=12345)",
            task_id="netdisk-rapid-1",
            status="pending",
        )

    async def _fake_schedule(chat_id: int, outcome: service.RapidSubmitOutcome) -> None:
        assert chat_id == 1001
        events.append(("schedule", outcome.task_id or ""))

    monkeypatch.setattr(handlers, "tg_send_message", _fake_send)
    monkeypatch.setattr(handlers, "submit_rapid_share", _fake_submit)
    monkeypatch.setattr(handlers, "schedule_rapid_task_terminal_notification", _fake_schedule)

    await handlers.handle_rapid_command(
        chat_id=1001,
        user_id=2002,
        arg_text="https://pan.quark.cn/s/qid dir=12345",
    )

    assert submitted == ["https://pan.quark.cn/s/qid"]
    assert events[0][0] == "send"
    assert "⚡ 已创建秒传任务" in events[0][1]
    assert "quark_share" in events[0][1]
    assert "单次指定目录 (cid=12345)" in events[0][1]
    assert "netdisk-rapid-1" in events[0][1]
    assert "pending" in events[0][1]
    assert events[1] == ("schedule", "netdisk-rapid-1")


@pytest.mark.asyncio
async def test_rapid_command_accepts_explicit_115_share(monkeypatch: pytest.MonkeyPatch) -> None:
    submitted: list[str] = []

    async def _fake_send(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _fake_submit(raw_url: str, **_kwargs: Any) -> service.RapidSubmitOutcome:
        submitted.append(raw_url)
        return service.RapidSubmitOutcome(ok=True, provider="115_share", task_id="task-115", status="pending", target_cid="0", target_label="115 默认目录")

    monkeypatch.setattr(handlers, "tg_send_message", _fake_send)
    monkeypatch.setattr(handlers, "submit_rapid_share", _fake_submit)

    await handlers.handle_rapid_command(chat_id=1001, user_id=2002, arg_text="https://115.com/s/swfdibe3wrb")

    assert submitted == ["https://115.com/s/swfdibe3wrb"]


@pytest.mark.asyncio
async def test_rapid_url_handler_consumes_supported_non_115_share_and_creates_task(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[str, str]] = []
    submitted: list[str] = []

    async def _fake_send(chat_id: int, text: str, **_kwargs: Any) -> None:
        assert chat_id == 1001
        events.append(("send", text))

    async def _fake_submit(raw_url: str, **kwargs: Any) -> service.RapidSubmitOutcome:
        submitted.append(raw_url)
        assert kwargs == {"target_cid": "12345", "password": "abcd"}
        return service.RapidSubmitOutcome(
            ok=True, provider="quark_share", task_id="task-q", status="pending", target_cid="12345", target_label="单次指定目录 (cid=12345)"
        )

    async def _fake_schedule(chat_id: int, outcome: service.RapidSubmitOutcome) -> None:
        assert chat_id == 1001
        events.append(("schedule", outcome.task_id or ""))

    monkeypatch.setattr(handlers, "tg_send_message", _fake_send)
    monkeypatch.setattr(handlers, "submit_rapid_share", _fake_submit)
    monkeypatch.setattr(handlers, "schedule_rapid_task_terminal_notification", _fake_schedule)

    consumed = await handlers.handle_rapid_url(
        chat_id=1001,
        user_id=2002,
        chat_type="private",
        url="https://pan.quark.cn/s/qid",
        ctx="https://pan.quark.cn/s/qid dir=12345 提取码：abcd",
    )

    assert consumed is True
    assert submitted == ["https://pan.quark.cn/s/qid"]
    assert events[0][0] == "send"
    assert "⚡ 已创建秒传任务" in events[0][1]
    assert events[1] == ("schedule", "task-q")


def test_rapid_url_handler_does_not_match_115_or_unsupported_urls() -> None:
    assert not handlers.is_rapid_share_url("https://115.com/s/swfdibe3wrb")
    assert not handlers.is_rapid_share_url("https://example.com/a")
    assert handlers.is_rapid_share_url("https://pan.baidu.com/s/1abc")


@pytest.mark.asyncio
async def test_rapid_runtime_unavailable_message_is_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    scheduled: list[str] = []

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    async def _fake_submit(_raw_url: str, **_kwargs: Any) -> service.RapidSubmitOutcome:
        return service.RapidSubmitOutcome(
            ok=False,
            provider="quark_share",
            target_cid="0",
            target_label="115 默认目录",
            error_code="NETDISK_RAPID_RUNTIME_UNAVAILABLE",
            error_message=service.redact_rapid_text("Bearer secret-token https://download.example/a?token=secret"),
        )

    async def _fake_schedule(_chat_id: int, outcome: service.RapidSubmitOutcome) -> None:
        scheduled.append(outcome.task_id or "")

    monkeypatch.setattr(handlers, "tg_send_message", _fake_send)
    monkeypatch.setattr(handlers, "submit_rapid_share", _fake_submit)
    monkeypatch.setattr(handlers, "schedule_rapid_task_terminal_notification", _fake_schedule)

    await handlers.handle_rapid_command(chat_id=1001, user_id=2002, arg_text="https://pan.quark.cn/s/qid")

    assert "NETDISK_RAPID_RUNTIME_UNAVAILABLE" in sent[0]
    assert "secret-token" not in sent[0]
    assert "download.example" not in sent[0]
    assert "token=secret" not in sent[0]
    assert scheduled == []


def test_register_commands_dispatches_to_rapid_command(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int, str]] = []

    async def _fake_handle_rapid_command(*, chat_id: int, user_id: int, arg_text: str) -> None:
        calls.append((chat_id, user_id, arg_text))

    monkeypatch.setattr(handlers, "handle_rapid_command", _fake_handle_rapid_command)

    reg = type("Reg", (), {"routes": {}, "add": lambda self, names, fn: self.routes.update({name: fn for name in names})})()
    rapid.register_commands(reg, chat_id=1001, user_id=2002, chat_type="private", args=["x"], arg_text="https://pan.quark.cn/s/qid")

    import asyncio

    asyncio.run(reg.routes["rapid"]())

    assert calls == [(1001, 2002, "https://pan.quark.cn/s/qid")]


def test_register_commands_uses_args_when_arg_text_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int, str]] = []

    async def _fake_handle_rapid_command(*, chat_id: int, user_id: int, arg_text: str) -> None:
        calls.append((chat_id, user_id, arg_text))

    monkeypatch.setattr(handlers, "handle_rapid_command", _fake_handle_rapid_command)

    reg = type("Reg", (), {"routes": {}, "add": lambda self, names, fn: self.routes.update({name: fn for name in names})})()
    rapid.register_commands(
        reg,
        chat_id=1001,
        user_id=2002,
        chat_type="private",
        args=["https://pan.quark.cn/s/qid", "dir=12345"],
        arg_text="",
    )

    import asyncio

    asyncio.run(reg.routes["rapid"]())

    assert calls == [(1001, 2002, "https://pan.quark.cn/s/qid dir=12345")]


@pytest.mark.asyncio
async def test_rapid_url_handler_consumes_runtime_unavailable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    async def _fake_submit(_raw_url: str, **_kwargs: Any) -> service.RapidSubmitOutcome:
        return service.RapidSubmitOutcome(
            ok=False,
            provider="quark_share",
            target_cid="0",
            target_label="115 默认目录",
            error_code="NETDISK_RAPID_RUNTIME_UNAVAILABLE",
            error_message="秒传运行时未就绪",
        )

    monkeypatch.setattr(handlers, "tg_send_message", _fake_send)
    monkeypatch.setattr(handlers, "submit_rapid_share", _fake_submit)

    consumed = await handlers.handle_rapid_url(
        chat_id=1001,
        user_id=2002,
        chat_type="private",
        url="https://pan.quark.cn/s/qid",
        ctx="https://pan.quark.cn/s/qid",
    )

    assert consumed is True
    assert "NETDISK_RAPID_RUNTIME_UNAVAILABLE" in sent[0]
