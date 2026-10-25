from __future__ import annotations

from typing import Any

import pytest

from services.netdisk_rapid.models import RapidShareEntry, RapidShareListing
from tg_bot.features import rapid
from tg_bot.features.rapid import handlers, service


@pytest.mark.asyncio
async def test_multifile_command_keeps_override_in_picker(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.rapid import pick_jobs

    pick_jobs.reset_pick_jobs()
    sent: list[dict[str, Any]] = []

    async def probe(raw_url: str, **kwargs: Any):
        return service.RapidProbeOutcome(
            ok=True,
            listing=RapidShareListing(
                entries=(
                    RapidShareEntry(name="a.bin", size=100, is_dir=False, ref="a"),
                    RapidShareEntry(name="b.bin", size=200, is_dir=False, ref="b"),
                ),
                total=2,
            ),
        )

    async def send(chat_id: int, text: str, **kwargs: Any):
        sent.append(kwargs)

    monkeypatch.setattr(handlers, "probe_rapid_share", probe)
    monkeypatch.setattr(handlers, "tg_send_message", send)
    await handlers.handle_rapid_command(chat_id=1001, user_id=2002, arg_text="https://pan.quark.cn/s/qid dir=12345")

    button = sent[0]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    token = button.split(":")[2]
    job = pick_jobs.get_pick_job(token)
    assert getattr(job, "target_cid_override", None) == "12345"


@pytest.mark.asyncio
async def test_plain_share_url_removes_attached_access_code_before_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    async def probe_and_route(**kwargs: Any):
        calls.append(kwargs)

    monkeypatch.setattr(handlers, "_probe_and_route", probe_and_route)
    await handlers.handle_rapid_url(
        chat_id=1001, user_id=2002, chat_type="private", url="https://cloud.189.cn/t/abc（访问码：abcd", ctx="链接：https://cloud.189.cn/t/abc（访问码：abcd）"
    )

    assert calls[0]["url"] == "https://cloud.189.cn/t/abc"
    assert calls[0]["password"] == "abcd"


def _single_file_listing() -> RapidShareListing:
    return RapidShareListing(entries=(RapidShareEntry(name="a.mkv", size=100, is_dir=False, ref="fa"),), total=1)


def _single_file_probe(provider: str = "quark_share"):
    """probe-first 路由：桩一个「单文件」探测结果，使 handler 走直接秒传分支。"""

    async def _fake_probe(raw_url: str, **_kwargs: Any) -> service.RapidProbeOutcome:
        listing = RapidShareListing(entries=(RapidShareEntry(name="a.mkv", size=100, is_dir=False, ref="fa"),), total=1)
        return service.RapidProbeOutcome(ok=True, provider=provider, listing=listing)

    return _fake_probe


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
        assert kwargs == {"target_cid": "12345", "entry_ref": "fa"}
        return service.RapidSubmitOutcome(
            ok=True,
            provider="quark_share",
            target_cid="12345",
            target_label="单次指定目录 (cid=12345)",
            task_id="netdisk-rapid-1",
            status="pending",
        )

    async def _fake_schedule(
        chat_id: int,
        outcome: service.RapidSubmitOutcome,
        *,
        file_name: str | None = None,
    ) -> None:
        assert chat_id == 1001
        assert file_name == "a.mkv"
        events.append(("schedule", outcome.task_id or ""))

    monkeypatch.setattr(handlers, "tg_send_message", _fake_send)
    monkeypatch.setattr(handlers, "submit_rapid_share", _fake_submit)
    monkeypatch.setattr(handlers, "probe_rapid_share", _single_file_probe())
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
async def test_rapid_command_leaves_explicit_115_share_to_the_regular_share_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    submitted: list[str] = []
    sent: list[str] = []

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    async def _fake_submit(raw_url: str, **_kwargs: Any) -> service.RapidSubmitOutcome:
        submitted.append(raw_url)
        return service.RapidSubmitOutcome(ok=True, provider="115_share", task_id="task-115", status="pending", target_cid="0", target_label="115 默认目录")

    monkeypatch.setattr(handlers, "tg_send_message", _fake_send)
    monkeypatch.setattr(handlers, "submit_rapid_share", _fake_submit)

    await handlers.handle_rapid_command(chat_id=1001, user_id=2002, arg_text="https://115.com/s/swfdibe3wrb")

    assert submitted == []
    assert sent == ["⚠️ 未识别到支持的秒传分享链接，请发送 /rapid <分享链接>。"]


@pytest.mark.asyncio
async def test_rapid_url_handler_consumes_supported_non_115_share_and_creates_task(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[str, str]] = []
    submitted: list[str] = []

    async def _fake_send(chat_id: int, text: str, **_kwargs: Any) -> None:
        assert chat_id == 1001
        events.append(("send", text))

    async def _fake_submit(raw_url: str, **kwargs: Any) -> service.RapidSubmitOutcome:
        submitted.append(raw_url)
        assert kwargs == {"target_cid": "12345", "password": "abcd", "entry_ref": "fa"}
        return service.RapidSubmitOutcome(
            ok=True, provider="quark_share", task_id="task-q", status="pending", target_cid="12345", target_label="单次指定目录 (cid=12345)"
        )

    async def _fake_schedule(
        chat_id: int,
        outcome: service.RapidSubmitOutcome,
        *,
        file_name: str | None = None,
    ) -> None:
        assert chat_id == 1001
        assert file_name == "a.mkv"
        events.append(("schedule", outcome.task_id or ""))

    async def _fake_probe(_raw_url: str, **_kwargs: Any) -> service.RapidProbeOutcome:
        return service.RapidProbeOutcome(ok=True, provider="quark_share", listing=_single_file_listing())

    monkeypatch.setattr(handlers, "tg_send_message", _fake_send)
    monkeypatch.setattr(handlers, "submit_rapid_share", _fake_submit)
    monkeypatch.setattr(handlers, "schedule_rapid_task_terminal_notification", _fake_schedule)
    monkeypatch.setattr(handlers, "probe_rapid_share", _fake_probe)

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
    monkeypatch.setattr(handlers, "probe_rapid_share", _single_file_probe())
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
    monkeypatch.setattr(handlers, "probe_rapid_share", _single_file_probe())

    consumed = await handlers.handle_rapid_url(
        chat_id=1001,
        user_id=2002,
        chat_type="private",
        url="https://pan.quark.cn/s/qid",
        ctx="https://pan.quark.cn/s/qid",
    )

    assert consumed is True
    assert "NETDISK_RAPID_RUNTIME_UNAVAILABLE" in sent[0]
