from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from tg_bot.features.rapid import service


def test_batch_expansion_failure_without_children_reports_reason():
    batch = SimpleNamespace(
        batch_id="batch-limit",
        total_count=None,
        success_count=0,
        failed_count=0,
        error_code="BATCH_EXPANSION_FAILED",
        error_message="NATIVE_PROVIDER_RATE_LIMITED: aliyun request was rejected",
    )

    text = service._format_batch_terminal_notification(service.RapidBatchNotificationContext(chat_id=1001, batch_id="batch-limit"), batch, status="failed")

    assert "BATCH_EXPANSION_FAILED" in text
    assert "NATIVE_PROVIDER_RATE_LIMITED" in text
    assert "稍后重新提交" in text


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_sends_success_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[int, str]] = []

    class FakeFacade:
        def __init__(self) -> None:
            self.calls = 0

        async def get_task(self, task_id: str):
            self.calls += 1
            status = "success" if self.calls >= 2 else "rapiding"
            return SimpleNamespace(
                task_id=task_id,
                status=status,
                provider="openlist",
                pending_name="Movie.2026.mkv",
                target_cid="0",
                error_code=None,
                error_message=None,
            )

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

    assert sent == [(1001, "✅ 入库完成\n文件：Movie.2026.mkv\n保存到：115 默认目录\n来源：夸克")]


def test_historical_confirmation_offers_new_share_entry_without_replay() -> None:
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

    assert "历史执行入口已退役" in text
    assert "重新发送分享链接" in text
    assert "继续后" not in text
    assert "task-1" in text
    buttons = keyboard["inline_keyboard"][0]
    assert [button["text"] for button in buttons] == ["❌ 取消"]
    assert not any("confirm:" in button["callback_data"] for button in buttons)


def test_historical_move_success_uses_unified_ingest_receipt() -> None:
    task = SimpleNamespace(
        task_id="task-1",
        status="success",
        transfer_mode="openlist_move",
        provider="openlist",
        source_path="/mount/Movie.mkv",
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

    assert text == "✅ 入库完成\n文件：Movie.mkv\n保存到：115 默认目录\n来源：夸克"


def test_id_only_terminal_context_recovers_file_and_positive_target_without_inventing_source() -> None:
    task = SimpleNamespace(
        task_id="task-1",
        status="success",
        provider="openlist",
        pending_name=None,
        source_path="/mount/movies/Movie.2026.mkv",
        target_cid="12345",
        error_code=None,
        error_message=None,
    )

    text = service._format_terminal_notification(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-1"),
        task,
        status="success",
    )

    assert text == "✅ 入库完成\n文件：Movie.2026.mkv\n保存到：单次指定目录 (cid=12345)"
    assert "来源：" not in text


@pytest.mark.parametrize(
    ("status", "title"),
    [
        ("cleaned", "✅ 入库完成"),
        ("cancelled", "⚠️ 入库已取消"),
        ("skipped", "⚠️ 未执行入库"),
    ],
)
def test_terminal_status_uses_readable_chinese_title(status: str, title: str) -> None:
    task = SimpleNamespace(
        status=status,
        provider="openlist",
        pending_name=None,
        source_path="/mount/Movie.mkv",
        target_cid="0",
    )

    text = service._format_terminal_notification(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-1"),
        task,
        status=status,
    )

    assert text == f"{title}\n文件：Movie.mkv\n保存到：115 默认目录"


def test_terminal_notification_omits_unreliable_fields() -> None:
    task = SimpleNamespace(
        status="success",
        provider="openlist",
        pending_name=None,
        source_path="https://example.invalid/share/84",
        target_cid="invalid",
    )

    text = service._format_terminal_notification(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-84"),
        task,
        status="success",
    )

    assert text == "✅ 入库完成"
    assert "84" not in text
    assert "-" not in text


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
    sent: list[tuple[str, dict[str, Any] | None]] = []

    class FakeFacade:
        async def get_task(self, task_id: str):
            return SimpleNamespace(
                task_id=task_id,
                status="failed",
                provider="openlist",
                pending_name="Movie.mkv",
                target_cid="0",
                error_code="QUARK_SHARE_NETWORK_FAILED",
                error_message="Bearer secret-token https://download.example/a?token=secret",
            )

    async def _fake_send(_chat_id: int, text: str, reply_markup: dict[str, Any] | None = None, **_kwargs: Any) -> None:
        sent.append((text, reply_markup))

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)

    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(
            chat_id=1001,
            task_id="task-failed",
            provider="baidu_share",
            target_label="115 默认目录",
        ),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert sent
    text, keyboard = sent[0]
    assert text.startswith("❌ 入库失败\n文件：Movie.mkv\n保存到：115 默认目录\n来源：百度\n原因：")
    assert "TARGET_RAPID_MISS" not in text
    assert "task-failed" not in text
    assert "secret-token" not in text
    assert "download.example" not in text
    assert keyboard is not None
    assert "task-failed" in str(keyboard)


@pytest.mark.parametrize(
    ("error_code", "expected_action"),
    [
        ("NATIVE_ACCOUNT_UNAVAILABLE", "config"),
        ("OPENLIST_PROVIDER_NOT_CONFIGURED", None),
        ("SOURCE_SHARE_PARSE_FAILED", None),
        ("QUARK_SHARE_PASSWORD_INVALID", None),
        ("QUARK_SHARE_RATE_LIMITED", "retry:task-failed"),
        ("QUARK_SHARE_NETWORK_FAILED", "retry:task-failed"),
        ("SOME_UNMAPPED_CODE", None),
    ],
)
def test_terminal_failure_buttons_follow_error_actionability(error_code: str, expected_action: str | None) -> None:
    task = SimpleNamespace(task_id="task-failed", error_code=error_code)

    keyboard = service._terminal_failure_keyboard(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-failed"),
        task,
        status="failed",
    )

    callback_data = str(keyboard or "")
    if expected_action is None:
        assert keyboard is None
    else:
        assert expected_action in callback_data
    if expected_action != "retry:task-failed":
        assert "retry:task-failed" not in callback_data


@pytest.mark.parametrize(
    ("error_code", "error_message"),
    [
        ("OPENLIST_AUTH_FAILED", "OpenList authentication failed"),
        ("OPENLIST_TRANSFER_TARGET_NOT_CONFIGURED", "OpenList target storage is not configured"),
    ],
)
def test_known_openlist_terminal_failures_offer_retired_share_entry(error_code: str, error_message: str) -> None:
    task = SimpleNamespace(
        task_id="task-failed",
        status="failed",
        provider="openlist",
        pending_name="Movie.mkv",
        target_cid="0",
        error_code=error_code,
        error_message=error_message,
    )

    text = service._format_terminal_notification(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-failed", provider="baidu_share"),
        task,
        status="failed",
    )

    assert "历史执行入口已退役" in text
    assert "重新发送分享链接" in text
    assert "PowerList" not in text
    assert "OpenList" not in text
    assert error_code not in text


def test_unknown_terminal_failure_keeps_original_readable_reason() -> None:
    task = SimpleNamespace(
        task_id="task-failed",
        status="failed",
        provider="openlist",
        pending_name="Movie.mkv",
        target_cid="0",
        error_code="TRANSCODER_REJECTED",
        error_message="媒体格式不受支持，请检查文件",
    )

    text = service._format_terminal_notification(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-failed"),
        task,
        status="failed",
    )

    assert "原因：媒体格式不受支持，请检查文件" in text


def test_unknown_terminal_failure_preserves_redacted_raw_reason_without_rebranding() -> None:
    task = SimpleNamespace(
        task_id="task-failed",
        status="failed",
        provider="openlist",
        pending_name="Movie.mkv",
        target_cid="0",
        error_code="TRANSCODER_REJECTED",
        error_message="OpenList rejected the media metadata",
    )

    text = service._format_terminal_notification(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-failed"),
        task,
        status="failed",
    )

    assert "原因：OpenList rejected the media metadata" in text
    assert "PowerList" not in text


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_sends_cancelled_terminal_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    class FakeFacade:
        async def get_task(self, task_id: str):
            return SimpleNamespace(
                task_id=task_id,
                status="cancelled",
                provider="openlist",
                pending_name="Movie.mkv",
                target_cid="0",
                error_code=None,
                error_message=None,
            )

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)

    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-cancelled", provider="uc_share", target_label="115 默认目录"),
        facade=FakeFacade(),
        poll_interval=0,
        timeout_seconds=10,
    )

    assert sent == ["⚠️ 入库已取消\n文件：Movie.mkv\n保存到：115 默认目录\n来源：UC"]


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

    result = await service._submit_selection_and_watch(
        FakeFacade(),
        job,
        ["fid-1"],
        service.RapidTargetDir("0", "115 默认目录"),
    )

    assert "已提交所选 1 个文件" in result
    assert scheduled == [(1001, "task-1", "quark_share", "115 默认目录")]


@pytest.mark.asyncio
async def test_watch_rapid_task_terminal_state_redirects_legacy_confirmation_without_replay(monkeypatch: pytest.MonkeyPatch) -> None:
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
    assert "历史执行入口已退役" in text
    assert "重新发送分享链接" in text
    assert "继续后" not in text
    assert keyboard is not None
    buttons = keyboard["inline_keyboard"][0]
    assert not any("confirm:" in button["callback_data"] for button in buttons)
    assert any(button["callback_data"].endswith("cancel:task-oversize") for button in buttons)
    assert [button["callback_data"] for button in buttons] == ["rapid:cancel:task-oversize"]


@pytest.mark.asyncio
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
    sleep_calls: list[float] = []

    # 假时钟：每次取时间走 0.6s，timeout=1 时恰好轮询一轮再超时。
    # 原先用真实时间 + timeout_seconds=0.0001，首次检查前只要耽搁约 0.1ms 就一轮都不跑（CI 上报「进行中 2」）。
    class FakeLoop:
        def __init__(self) -> None:
            self.now = 0.0

        def time(self) -> float:
            self.now += 0.6
            return self.now

    class FakeFacade:
        async def get_task(self, task_id: str):
            if task_id == "task-done":
                return SimpleNamespace(task_id=task_id, status="success", provider="quark_share", error_code=None, error_message=None)
            return SimpleNamespace(task_id=task_id, status="rapiding", provider="quark_share", error_code=None, error_message=None)

    async def _fake_send(chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append((chat_id, text))

    async def _fake_sleep(value: float) -> None:
        sleep_calls.append(value)

    monkeypatch.setattr(service, "tg_send_message", _fake_send, raising=False)
    monkeypatch.setattr(service.asyncio, "get_running_loop", lambda: FakeLoop())
    monkeypatch.setattr(service.asyncio, "sleep", _fake_sleep)

    await service.watch_rapid_multi_task_terminal_state(
        service.RapidMultiTaskNotificationContext(
            chat_id=1001,
            task_ids=("task-done", "task-stuck"),
            target_label="115 默认目录",
        ),
        facade=FakeFacade(),
        poll_interval=0.1,
        timeout_seconds=1,
    )

    assert sleep_calls == [0.1]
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


@pytest.mark.parametrize(
    "source_type,target_type,route_mode,retired",
    [
        ("provider_share_entry", "115_normal", "native_only", False),
        ("provider_share_entry", "115_open", "native_only", True),
        ("provider_share_entry", "115_normal", "openlist", True),
        ("openlist_path", "115_normal", "native_only", True),
    ],
)
def test_confirmation_prompt_keeps_native_continue_and_blocks_legacy_replay(source_type: str, target_type: str, route_mode: str, retired: bool) -> None:
    task = SimpleNamespace(
        task_id="task-confirm",
        status="awaiting_confirmation",
        source_type=source_type,
        target_type=target_type,
        route_mode=route_mode,
        pending_name="Movie.mkv",
        total_bytes=1024,
        provider="quark_share",
    )
    text, keyboard = service._format_confirmation_prompt(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="task-confirm", provider="quark_share", target_label="115 默认目录"), task
    )
    buttons = [button for row in keyboard["inline_keyboard"] for button in row]
    if retired:
        assert "历史执行入口已退役" in text
        assert "重新发送分享链接" in text
        assert all("confirm:" not in button["callback_data"] for button in buttons)
    else:
        assert "继续" in text
        assert any(button["callback_data"].endswith("confirm:task-confirm") for button in buttons)
    assert any(button["callback_data"].endswith("cancel:task-confirm") for button in buttons)


@pytest.mark.asyncio
async def test_confirm_rapid_task_returns_retired_error_without_enqueue() -> None:
    class Facade:
        def __init__(self) -> None:
            self.confirmed: list[str] = []
            self.enqueued: list[str] = []

        async def confirm_task(self, task_id: str):
            self.confirmed.append(task_id)
            raise service.NetdiskRapidError("OPENLIST_RETIRED", "legacy execution retired token=secret")

    facade = Facade()
    outcome = await service.confirm_rapid_task("history-task", facade=facade)
    assert outcome.ok is False
    assert outcome.error_code == "OPENLIST_RETIRED"
    assert "secret" not in outcome.error_message
    assert facade.confirmed == ["history-task"]
    assert facade.enqueued == []
