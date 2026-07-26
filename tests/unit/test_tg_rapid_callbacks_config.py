from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_capabilities import OpenListCapabilities, OpenListProviderCapability
from tg_bot.features.rapid import callbacks, service, views


def _button_texts(markup: dict[str, Any]) -> list[str]:
    return [str(button.get("text") or "") for row in markup.get("inline_keyboard", []) for button in row]


def test_rapid_menu_keyboard_contains_first_version_actions_without_bulk_operations() -> None:
    keyboard = views.build_rapid_menu_keyboard()
    labels = _button_texts(keyboard)

    assert labels == [
        "➕ 新建秒传",
        "📋 任务列表",
        "❌ 失败任务",
        "📂 目标目录",
        "🔎 配置检查",
        "❓ 使用说明",
        "⬅️ 返回",
    ]
    all_text = "\n".join(labels)
    assert "重试全部" not in all_text
    assert "取消全部" not in all_text


@pytest.mark.asyncio
async def test_config_check_text_masks_sensitive_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        service,
        "get_settings",
        lambda: SimpleNamespace(
            NETDISK_RAPID_ENABLED=True,
            NETDISK_RAPID_OPENLIST_BASE_URL="https://openlist.example",
            NETDISK_RAPID_OPENLIST_TOKEN="openlist-secret-token",
            CLOUD115_COOKIE="UID=secret-cookie",
            CLOUD115_OPEN_ACCESS_TOKEN="open-secret-token",
            NETDISK_RAPID_ALLOW_HYBRID_HASH=False,
            NETDISK_RAPID_HYBRID_MAX_BYTES=0,
            NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED=False,
            NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES=0,
            NETDISK_RAPID_BATCH_MAX_CONCURRENCY=2,
            NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS=3600,
            NETDISK_RAPID_CLEANUP_BATCH_SIZE=20,
            CLOUD115_DIR_MODE="custom",
            CLOUD115_TARGET_WP_PATH_ID="12345",
            CLOUD115_TARGET_WP_PATH_NAME="电影",
        ),
    )

    class FakeFacade:
        async def get_openlist_capabilities(self, *, refresh: bool = False):
            assert refresh is False
            return OpenListCapabilities(
                "discovered",
                (
                    OpenListProviderCapability("quark_share", True, True),
                    OpenListProviderCapability("uc_share", False, True, "token=secret https://upstream.invalid"),
                ),
                datetime(2026, 7, 12, tzinfo=UTC),
            )

    text = await service.build_config_check_text(facade=FakeFacade())

    assert "🔎 秒传配置检查" in text
    assert "Rapid：✅ 已启用" in text
    assert "OpenList：✅ Base URL 已配置 / ✅ Token 已配置" in text
    assert "115 普通通道：✅ Cookie 已配置" in text
    assert "115 Open 通道：✅ 已配置" in text
    assert "动态来源：夸克 可用，UC 未配置" in text
    assert "能力模式：实时发现" in text
    assert "默认目标目录：自定义：电影 (cid=12345)" in text
    assert "openlist-secret-token" not in text
    assert "secret-cookie" not in text
    assert "open-secret-token" not in text
    assert "https://openlist.example" not in text


@pytest.mark.asyncio
async def test_list_rapid_tasks_uses_keyword_status_filter() -> None:
    now = datetime(2026, 7, 5, tzinfo=UTC)
    calls: list[dict[str, Any]] = []

    class FakeFacade:
        async def list_task_page(self, **kwargs: Any):
            calls.append(kwargs)
            return (
                (
                    SimpleNamespace(
                        task_id="netdisk-rapid-1",
                        provider="quark_share",
                        status="failed",
                        updated_at=now,
                        error_code="TARGET_RAPID_MISS",
                        error_message="miss https://download.example/a?token=secret",
                    ),
                ),
                None,
            )

    page = await service.list_rapid_tasks(status="failed", facade=FakeFacade(), limit=5)

    assert calls == [{"limit": 5, "cursor": None, "status": "failed"}]
    assert page.next_cursor is None
    assert page.tasks[0].task_id == "netdisk-rapid-1"
    assert "download.example" not in page.tasks[0].error_message
    assert "token=secret" not in page.tasks[0].error_message


@pytest.mark.asyncio
async def test_retry_and_cancel_task_call_facade_and_map_domain_errors() -> None:
    calls: list[tuple[str, str]] = []

    class FakeFacade:
        async def retry_task(self, task_id: str):
            calls.append(("retry", task_id))
            return SimpleNamespace(task_id="task-1", status="pending")

        async def cancel_task(self, task_id: str):
            calls.append(("cancel", task_id))
            raise NetdiskRapidError("TASK_ALREADY_RUNNING", "Bearer secret-token https://download.example/a")

    retry = await service.retry_rapid_task("task-1", facade=FakeFacade())
    cancel = await service.cancel_rapid_task("task-1", facade=FakeFacade())

    assert retry.ok is True
    assert retry.task_id == "task-1"
    assert cancel.ok is False
    assert cancel.error_code == "TASK_ALREADY_RUNNING"
    assert "secret-token" not in cancel.error_message
    assert "download.example" not in cancel.error_message
    assert calls == [("retry", "task-1"), ("cancel", "task-1")]


@pytest.mark.asyncio
async def test_rapid_callbacks_dispatch_list_retry_cancel_and_config(monkeypatch: pytest.MonkeyPatch) -> None:
    answered: list[tuple[str, str]] = []
    edited: list[str] = []
    sent: list[str] = []
    actions: list[tuple[str, str | None]] = []

    async def _fake_answer(cb_id: str, text: str) -> None:
        answered.append((cb_id, text))

    async def _fake_edit(_chat_id: int, _message_id: int, text: str, **_kwargs: Any) -> None:
        edited.append(text)

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    async def _fake_list_tasks(*, status: str | None, **_kwargs: Any):
        actions.append(("list", status))
        return service.RapidTaskPage(
            tasks=(
                service.RapidTaskSummary(
                    task_id="netdisk-rapid-1",
                    provider="quark_share",
                    status="failed",
                    updated_at="2026-07-05 12:00:00",
                    error_code="TARGET_RAPID_MISS",
                    error_message="miss",
                ),
            ),
            next_cursor=None,
        )

    async def _fake_retry(task_id: str, **_kwargs: Any):
        actions.append(("retry", task_id))
        return service.RapidOperationOutcome(ok=True, task_id=task_id, status="pending")

    async def _fake_cancel(task_id: str, **_kwargs: Any):
        actions.append(("cancel", task_id))
        return service.RapidOperationOutcome(ok=True, task_id=task_id, status="cancel_request")

    monkeypatch.setattr(callbacks, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _fake_edit)
    monkeypatch.setattr(callbacks, "tg_send_message", _fake_send)
    monkeypatch.setattr(callbacks, "list_rapid_tasks", _fake_list_tasks)
    monkeypatch.setattr(callbacks, "retry_rapid_task", _fake_retry)
    monkeypatch.setattr(callbacks, "cancel_rapid_task", _fake_cancel)

    async def _build_config_check_text() -> str:
        return "🔎 秒传配置检查"

    monkeypatch.setattr(callbacks, "build_config_check_text", _build_config_check_text)

    base_cb = {"id": "cb", "message": {"message_id": 501, "chat": {"id": 1001}}, "from": {"id": 2002}}
    await callbacks.process_rapid_callback({**base_cb, "data": "rapid:list:failed"})
    await callbacks.process_rapid_callback({**base_cb, "data": "rapid:retry:task-1"})
    await callbacks.process_rapid_callback({**base_cb, "data": "rapid:cancel:task-1"})
    await callbacks.process_rapid_callback({**base_cb, "data": "rapid:config"})

    assert answered == [("cb", ""), ("cb", ""), ("cb", ""), ("cb", "")]
    assert actions == [("list", "failed"), ("retry", "task-1"), ("cancel", "task-1")]
    assert "netdisk-rapid-1" in edited[0]
    assert "已请求重试" in sent[0]
    assert "已请求取消" in sent[1]
    assert sent[2] == "🔎 秒传配置检查"


@pytest.mark.asyncio
async def test_config_check_text_says_unconfigured_when_sensitive_values_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        service,
        "get_settings",
        lambda: SimpleNamespace(
            NETDISK_RAPID_ENABLED=False,
            NETDISK_RAPID_OPENLIST_BASE_URL=None,
            NETDISK_RAPID_OPENLIST_TOKEN=None,
            CLOUD115_COOKIE=None,
            CLOUD115_OPEN_ACCESS_TOKEN=None,
            NETDISK_RAPID_ALLOW_HYBRID_HASH=False,
            NETDISK_RAPID_HYBRID_MAX_BYTES=0,
            NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED=False,
            NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES=0,
            NETDISK_RAPID_BATCH_MAX_CONCURRENCY=2,
            NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS=3600,
            NETDISK_RAPID_CLEANUP_BATCH_SIZE=20,
            CLOUD115_DIR_MODE="default",
            CLOUD115_TARGET_WP_PATH_ID=None,
            CLOUD115_TARGET_WP_PATH_NAME=None,
        ),
    )

    monkeypatch.setattr(service, "get_rapid_facade", lambda: None)
    text = await service.build_config_check_text(facade=None)

    assert "OpenList：❌ Base URL 未配置 / ❌ Token 未配置" in text
    assert "115 普通通道：❌ Cookie 未配置" in text
    assert "115 Open 通道：❌ 未配置" in text
    assert "能力模式：检测失败（秒传运行时未就绪）" in text


@pytest.mark.asyncio
async def test_config_check_describes_legacy_mode() -> None:
    class LegacyFacade:
        async def get_openlist_capabilities(self, *, refresh: bool = False):
            assert refresh is False
            return OpenListCapabilities("legacy_create_probe", (), datetime(2026, 7, 12, tzinfo=UTC))

    text = await service.build_config_check_text(facade=LegacyFacade())

    assert "能力模式：兼容检测（首次任务时验证）" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["OPENLIST_AUTH_FAILED", "OPENLIST_CAPABILITY_CHECK_FAILED"])
async def test_config_check_formats_capability_errors_without_secrets(code: str) -> None:
    class ErrorFacade:
        async def get_openlist_capabilities(self, *, refresh: bool = False):
            raise NetdiskRapidError(code, "token=secret https://upstream.invalid")

    text = await service.build_config_check_text(facade=ErrorFacade())

    assert "能力模式：检测失败" in text
    assert "secret" not in text
    assert "upstream.invalid" not in text


@pytest.mark.asyncio
async def test_config_check_marks_non_temporary_provider_unsupported() -> None:
    class UnsupportedFacade:
        async def get_openlist_capabilities(self, *, refresh: bool = False):
            return OpenListCapabilities(
                "discovered",
                (OpenListProviderCapability("quark_share", True, False),),
                datetime(2026, 7, 12, tzinfo=UTC),
            )

    text = await service.build_config_check_text(facade=UnsupportedFacade())

    assert "夸克 不支持" in text


@pytest.mark.asyncio
async def test_list_rapid_tasks_maps_facade_errors_with_redaction() -> None:
    class FakeFacade:
        async def list_task_page(self, **_kwargs: Any):
            raise NetdiskRapidError("VALIDATION_ERROR", "Bearer secret-token https://download.example/a?token=secret")

    page = await service.list_rapid_tasks(status="bad", facade=FakeFacade())

    assert page.error_code == "VALIDATION_ERROR"
    assert "secret-token" not in page.error_message
    assert "download.example" not in page.error_message


@pytest.mark.asyncio
async def test_list_rapid_tasks_running_group_filters_active_statuses_locally() -> None:
    calls: list[dict[str, Any]] = []
    tasks = (
        SimpleNamespace(task_id="pending-task", provider="quark_share", status="pending", updated_at=None),
        SimpleNamespace(task_id="hashing-task", provider="baidu_share", status="hashing", updated_at=None),
        SimpleNamespace(task_id="rapiding-task", provider="uc_share", status="rapiding", updated_at=None),
        SimpleNamespace(task_id="moving-task", provider="quark_share", status="moving", updated_at=None),
        SimpleNamespace(task_id="success-task", provider="123_share", status="success", updated_at=None),
        SimpleNamespace(task_id="failed-task", provider="189_share", status="failed", updated_at=None),
    )

    class FakeFacade:
        async def list_task_page(self, **kwargs: Any):
            calls.append(kwargs)
            if kwargs["status"] == "running":
                return (), None
            return tasks, None

    page = await service.list_rapid_tasks(status="running", facade=FakeFacade())

    assert calls == [{"limit": 8, "cursor": None, "status": None}]
    assert [item.task_id for item in page.tasks] == ["pending-task", "hashing-task", "rapiding-task", "moving-task"]


@pytest.mark.asyncio
async def test_list_rapid_tasks_running_group_scans_later_pages_until_active_task_found() -> None:
    calls: list[dict[str, Any]] = []

    class FakeFacade:
        async def list_task_page(self, **kwargs: Any):
            calls.append(kwargs)
            assert kwargs["status"] is None
            if kwargs["cursor"] is None:
                return (
                    tuple(
                        SimpleNamespace(
                            task_id=f"success-{idx}",
                            provider="quark_share",
                            status="success",
                            updated_at=None,
                        )
                        for idx in range(kwargs["limit"])
                    ),
                    "success-7",
                )
            return (
                (
                    SimpleNamespace(
                        task_id="hashing-late",
                        provider="baidu_share",
                        status="hashing",
                        updated_at=None,
                    ),
                ),
                None,
            )

    page = await service.list_rapid_tasks(status="running", facade=FakeFacade(), limit=8)

    assert calls == [
        {"limit": 8, "cursor": None, "status": None},
        {"limit": 8, "cursor": "success-7", "status": None},
    ]
    assert [item.task_id for item in page.tasks] == ["hashing-late"]


@pytest.mark.asyncio
async def test_list_callback_keeps_filter_and_operation_buttons(monkeypatch: pytest.MonkeyPatch) -> None:
    edited: list[tuple[str, dict[str, Any] | None]] = []

    async def _fake_answer(_cb_id: str, _text: str) -> None:
        return None

    async def _fake_edit(_chat_id: int, _message_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        edited.append((text, reply_markup))

    async def _fake_list_tasks(*, status: str | None, **_kwargs: Any):
        return service.RapidTaskPage(
            tasks=(
                service.RapidTaskSummary(
                    task_id="failed-task",
                    provider="quark_share",
                    status="failed",
                    updated_at="2026-07-05 12:00:00",
                    error_code="TARGET_RAPID_MISS",
                    error_message="miss",
                ),
                service.RapidTaskSummary(
                    task_id="running-task",
                    provider="baidu_share",
                    status="rapiding",
                    updated_at="2026-07-05 12:01:00",
                ),
                service.RapidTaskSummary(
                    task_id="moving-task",
                    provider="quark_share",
                    status="moving",
                    updated_at="2026-07-05 12:02:00",
                ),
            ),
            next_cursor=None,
        )

    monkeypatch.setattr(callbacks, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _fake_edit)
    monkeypatch.setattr(callbacks, "list_rapid_tasks", _fake_list_tasks)

    await callbacks.process_rapid_callback(
        {
            "id": "cb",
            "data": "rapid:list:all",
            "message": {"message_id": 501, "chat": {"id": 1001}},
            "from": {"id": 2002},
        }
    )

    markup = edited[0][1]
    buttons = [button for row in markup["inline_keyboard"] for button in row]
    labels = [button["text"] for button in buttons]
    callback_data = [button["callback_data"] for button in buttons]

    assert {"全部", "进行中", "成功", "失败"}.issubset(set(labels))
    assert "🔁 重试 failed-task" in labels
    assert "⛔ 取消 running-task" in labels
    assert "⛔ 取消 moving-task" in labels
    assert "rapid:retry:failed-task" in callback_data
    assert "rapid:cancel:running-task" in callback_data
    assert "rapid:cancel:moving-task" in callback_data


@pytest.mark.asyncio
async def test_list_callback_shows_runtime_unavailable_when_facade_provider_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    edited: list[tuple[str, dict[str, Any] | None]] = []

    async def _fake_answer(_cb_id: str, _text: str) -> None:
        return None

    async def _fake_edit(_chat_id: int, _message_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        edited.append((text, reply_markup))

    def _raise_provider() -> None:
        raise RuntimeError("Bearer secret-token https://download.example/a?token=secret")

    monkeypatch.setattr(callbacks, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _fake_edit)
    service.set_rapid_facade_provider(_raise_provider)
    try:
        await callbacks.process_rapid_callback(
            {
                "id": "cb",
                "data": "rapid:list:all",
                "message": {"message_id": 501, "chat": {"id": 1001}},
                "from": {"id": 2002},
            }
        )
    finally:
        service.set_rapid_facade_provider(None)

    text = edited[0][0]
    assert "任务列表读取失败" in text
    assert "NETDISK_RAPID_RUNTIME_UNAVAILABLE" in text
    assert "暂无任务" not in text
    assert "secret-token" not in text
    assert "download.example" not in text


@pytest.mark.asyncio
async def test_help_text_does_not_promise_115_support(monkeypatch: pytest.MonkeyPatch) -> None:
    """115 已从秒传来源移除（含显式 /rapid），帮助文案不得再承诺 115。"""
    sent: list[str] = []

    async def _fake_answer(_cb_id: str, _text: str) -> None:
        return None

    async def _fake_send(_chat_id: int, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    monkeypatch.setattr(callbacks, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callbacks, "tg_send_message", _fake_send)

    await callbacks.process_rapid_callback(
        {
            "id": "cb",
            "data": "rapid:help",
            "message": {"message_id": 501, "chat": {"id": 1001}},
            "from": {"id": 2002},
        }
    )

    assert len(sent) == 1
    assert "115" not in sent[0]
