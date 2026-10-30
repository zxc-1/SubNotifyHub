from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from tests.unit.test_app_handlers_cloud115_live_storage_pr107 import _load_handlers_cloud115_with_fake_modules


def test_handlers_cloud115_offline_submit_returns_timeout_contract(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    edits: list[str] = []

    async def _raise_timeout(*args, **kwargs):
        raise asyncio.TimeoutError()

    async def _fake_send_message_ret(chat_id: int, text: str):
        return 55

    async def _fake_edit_message(chat_id: int, message_id: int, text: str):
        edits.append(text)

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "direct"
    modules["tg_bot.features.cloud115"].handle_cloud115_offline = _raise_timeout
    handlers_module.tg_send_message_ret = _fake_send_message_ret
    handlers_module.tg_edit_message = _fake_edit_message

    result = asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=None,
            job_id="job-1",
        )
    )

    assert result["job_id"] == "job-1"
    assert result["error_code"] == "timeout"
    assert result["terminal"] is True
    assert edits[-1].startswith("❌ 提交离线任务超时")


def test_handlers_cloud115_offline_submit_returns_internal_error_contract(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    edits: list[str] = []

    async def _raise_runtime(*args, **kwargs):
        raise RuntimeError("boom")

    async def _fake_send_message_ret(chat_id: int, text: str):
        return 55

    async def _fake_edit_message(chat_id: int, message_id: int, text: str):
        edits.append(text)

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "direct"
    modules["tg_bot.features.cloud115"].handle_cloud115_offline = _raise_runtime
    handlers_module.tg_send_message_ret = _fake_send_message_ret
    handlers_module.tg_edit_message = _fake_edit_message

    result = asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=None,
            job_id="job-2",
        )
    )

    assert result["job_id"] == "job-2"
    assert result["error_code"] == "internal_error"
    assert result["terminal"] is True
    assert edits[-1].startswith("❌ 提交离线任务失败")


def test_handlers_cloud115_offline_submit_returns_empty_receipt_contract(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    edits: list[str] = []

    async def _return_empty(*args, **kwargs):
        return []

    async def _fake_send_message_ret(chat_id: int, text: str):
        return 55

    async def _fake_edit_message(chat_id: int, message_id: int, text: str):
        edits.append(text)

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "direct"
    modules["tg_bot.features.cloud115"].handle_cloud115_offline = _return_empty
    handlers_module.tg_send_message_ret = _fake_send_message_ret
    handlers_module.tg_edit_message = _fake_edit_message

    result = asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=None,
            job_id="job-3",
        )
    )

    assert result["job_id"] == "job-3"
    assert result["error_code"] == "empty_receipt"
    assert result["terminal"] is True
    assert edits[-1] == "ℹ️ 已处理（无回执输出）"


def test_handlers_cloud115_offline_submit_returns_non_terminal_contract_when_waiting_for_dir_pick(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    picker_calls: list[dict[str, object]] = []

    async def _fake_start_picker(**kwargs):
        picker_calls.append(dict(kwargs))

    async def _fake_send_message_ret(chat_id: int, text: str):
        return 77

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "ask"
    modules["tg_bot.features.cloud115"].start_offdir_picker = _fake_start_picker
    handlers_module.tg_send_message_ret = _fake_send_message_ret

    result = asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=None,
            job_id="job-4",
        )
    )

    assert result == {
        "job_id": "job-4",
        "error_code": None,
        "messages": [],
        "processing_message_id": 77,
        "terminal": False,
    }
    assert picker_calls == [
        {
            "chat_id": 10,
            "user_id": 20,
            "urls": ["magnet:?xt=urn:btih:abc"],
            "edit_message_id": 77,
        }
    ]


def test_handlers_cloud115_offline_submit_removes_handed_off_anchor_when_existing_picker_owns_another_message(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    picker_calls: list[dict[str, object]] = []
    deleted: list[tuple[int, int]] = []
    edited: list[tuple[int, int, str]] = []

    async def _fake_start_picker(**kwargs):
        picker_calls.append(dict(kwargs))

    async def _fake_delete_message(chat_id: int, message_id: int) -> None:
        deleted.append((chat_id, message_id))

    async def _fake_edit_message(chat_id: int, message_id: int, text: str) -> None:
        edited.append((chat_id, message_id, text))

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "ask"
    modules["tg_bot.common.session_manager"].SESSION_MANAGER = SimpleNamespace(find_active_by_owner=lambda *args, **kwargs: SimpleNamespace(message_id=66))
    modules["tg_bot.features.cloud115"].start_offdir_picker = _fake_start_picker
    monkeypatch.setattr(handlers_module, "tg_delete_message", _fake_delete_message, raising=False)
    monkeypatch.setattr(handlers_module, "tg_edit_message", _fake_edit_message)

    result = asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=91,
            job_id="job-existing-picker",
        )
    )

    assert result == {
        "job_id": "job-existing-picker",
        "error_code": None,
        "messages": [],
        "processing_message_id": 66,
        "terminal": False,
    }
    assert picker_calls == [
        {
            "chat_id": 10,
            "user_id": 20,
            "urls": ["magnet:?xt=urn:btih:abc"],
            "edit_message_id": 66,
        }
    ]
    assert deleted == [(10, 91)]
    assert edited == []


def test_handlers_cloud115_offline_submit_marks_superseded_anchor_when_delete_fails(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    edited: list[tuple[int, int, str]] = []

    async def _fake_start_picker(**_kwargs):
        return None

    async def _delete_fails(_chat_id: int, _message_id: int) -> None:
        raise RuntimeError("delete failed")

    async def _fake_edit_message(chat_id: int, message_id: int, text: str) -> None:
        edited.append((chat_id, message_id, text))

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "ask"
    modules["tg_bot.common.session_manager"].SESSION_MANAGER = SimpleNamespace(find_active_by_owner=lambda *args, **kwargs: SimpleNamespace(message_id=66))
    modules["tg_bot.features.cloud115"].start_offdir_picker = _fake_start_picker
    monkeypatch.setattr(handlers_module, "tg_delete_message", _delete_fails)
    monkeypatch.setattr(handlers_module, "tg_edit_message", _fake_edit_message)

    asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=91,
            job_id="job-existing-picker",
        )
    )

    assert edited == [(10, 91, "📥 本次离线链接已合并到已有目录选择消息，请在那条消息继续操作。")]


def test_handlers_cloud115_offline_submit_reports_handoff_after_terminal_receipt_rendered(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    handoffs: list[int] = []

    async def _return_receipt(*_args, **_kwargs):
        return [modules["tg_bot.common.outmsg"].TgOutMessage.plain("✅ owner receipt")]

    async def _fake_edit_message(_chat_id: int, _message_id: int, _text: str) -> bool:
        return True

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "direct"
    modules["tg_bot.features.cloud115"].handle_cloud115_offline = _return_receipt
    handlers_module.tg_edit_message = _fake_edit_message

    asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=91,
            job_id="job-handoff",
            on_anchor_handoff=handoffs.append,
        )
    )

    assert handoffs == [91]


def test_handlers_cloud115_offline_submit_does_not_report_handoff_when_receipt_edit_is_unconfirmed_and_resend_fails(monkeypatch) -> None:
    # 编辑结果说不准（None）时会改发一条新回执；新回执也发不出去才按失败处理：不交接，由上层把锚点改成失败提示
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    handoffs: list[int] = []
    resent: list[str] = []

    async def _return_receipt(*_args, **_kwargs):
        return [modules["tg_bot.common.outmsg"].TgOutMessage.plain("✅ owner receipt")]

    async def _unconfirmed_edit(_chat_id: int, _message_id: int, _text: str) -> None:
        return None

    async def _resend_fails(_chat_id: int, text: str):
        resent.append(text)
        return None

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "direct"
    modules["tg_bot.features.cloud115"].handle_cloud115_offline = _return_receipt
    handlers_module.tg_edit_message = _unconfirmed_edit
    handlers_module.tg_send_message_ret = _resend_fails

    with pytest.raises(RuntimeError, match="未确认渲染成功"):
        asyncio.run(
            handlers_module.run_cloud115_offline_submit(
                chat_id=10,
                user_id=20,
                urls=["magnet:?xt=urn:btih:abc"],
                wp_path_id_override=None,
                edit_message_id=91,
                job_id="job-handoff",
                on_anchor_handoff=handoffs.append,
            )
        )

    assert handoffs == []
    assert resent == ["✅ owner receipt"]


_KB = {"inline_keyboard": [[{"text": "查看", "callback_data": "x"}]]}


@pytest.mark.parametrize("with_keyboard", [False, True], ids=["plain", "keyboard"])
def test_handlers_cloud115_offline_submit_resends_receipt_when_edit_result_is_unclear(monkeypatch, with_keyboard: bool) -> None:
    # 编辑 5xx/超时时说不准改没改成：任务其实已经提交了，不能抛错让上层把锚点改成「后台提交失败」（用户照提示重试会再提交一次），
    # 改发一条内容相同的新回执，交接给新消息
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    handoffs: list[int] = []
    resent: list[tuple[str, object]] = []
    receipt = SimpleNamespace(text="✅ owner receipt", reply_markup=_KB if with_keyboard else None)

    async def _return_receipt(*_args, **_kwargs):
        return [receipt]

    async def _unconfirmed_edit(*_args, **_kwargs) -> None:
        return None

    async def _resend(_chat_id: int, text: str, reply_markup=None):
        resent.append((text, reply_markup))
        return 77

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "direct"
    modules["tg_bot.features.cloud115"].handle_cloud115_offline = _return_receipt
    handlers_module.tg_edit_message = _unconfirmed_edit
    handlers_module.tg_edit_message_kb = _unconfirmed_edit
    handlers_module.tg_send_message_ret = _resend

    result = asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=91,
            job_id="job-handoff",
            on_anchor_handoff=handoffs.append,
        )
    )

    assert resent == [("✅ owner receipt", _KB if with_keyboard else None)]
    assert handoffs == [77]
    assert result["terminal"] is True and result["error_code"] is None


def test_handlers_cloud115_offline_submit_resends_receipt_without_handoff_callback(monkeypatch) -> None:
    # 没有上层锚点（直接调用）时同样改发：不然用户只看到「正在提交…」，以为没提交又发一次
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    resent: list[str] = []

    async def _return_receipt(*_args, **_kwargs):
        return [modules["tg_bot.common.outmsg"].TgOutMessage.plain("✅ owner receipt")]

    async def _unconfirmed_edit(*_args, **_kwargs) -> None:
        return None

    async def _resend(_chat_id: int, text: str):
        resent.append(text)
        return 77

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "direct"
    modules["tg_bot.features.cloud115"].handle_cloud115_offline = _return_receipt
    handlers_module.tg_edit_message = _unconfirmed_edit
    handlers_module.tg_send_message_ret = _resend

    asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10, user_id=20, urls=["magnet:?xt=urn:btih:abc"], wp_path_id_override=None, edit_message_id=91, job_id="job-1"
        )
    )

    assert resent == ["✅ owner receipt"]


def test_handlers_cloud115_offline_submit_does_not_resend_when_receipt_edit_succeeded(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    resent: list[str] = []

    async def _return_receipt(*_args, **_kwargs):
        return [modules["tg_bot.common.outmsg"].TgOutMessage.plain("✅ owner receipt")]

    async def _edit_ok(*_args, **_kwargs) -> bool:
        return True

    async def _resend(_chat_id: int, text: str):
        resent.append(text)
        return 77

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "direct"
    modules["tg_bot.features.cloud115"].handle_cloud115_offline = _return_receipt
    handlers_module.tg_edit_message = _edit_ok
    handlers_module.tg_send_message_ret = _resend

    asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10, user_id=20, urls=["magnet:?xt=urn:btih:abc"], wp_path_id_override=None, edit_message_id=91, job_id="job-1"
        )
    )

    assert resent == []


def test_handlers_cloud115_offline_submit_does_not_report_handoff_before_existing_picker_renders(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    handoffs: list[int] = []

    async def _picker_fails(**_kwargs):
        raise RuntimeError("picker render failed")

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "ask"
    modules["tg_bot.common.session_manager"].SESSION_MANAGER = SimpleNamespace(find_active_by_owner=lambda *args, **kwargs: SimpleNamespace(message_id=66))
    modules["tg_bot.features.cloud115"].start_offdir_picker = _picker_fails

    with pytest.raises(RuntimeError, match="picker render failed"):
        asyncio.run(
            handlers_module.run_cloud115_offline_submit(
                chat_id=10,
                user_id=20,
                urls=["magnet:?xt=urn:btih:abc"],
                wp_path_id_override=None,
                edit_message_id=91,
                job_id="job-handoff",
                on_anchor_handoff=handoffs.append,
            )
        )

    assert handoffs == []


def test_handlers_cloud115_offline_submit_requires_confirmed_existing_picker_render_before_handoff(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    handoffs: list[int] = []

    async def _picker_render_unconfirmed(**_kwargs):
        return None

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "ask"
    modules["tg_bot.common.session_manager"].SESSION_MANAGER = SimpleNamespace(find_active_by_owner=lambda *args, **kwargs: SimpleNamespace(message_id=66))
    modules["tg_bot.features.cloud115"].start_offdir_picker = _picker_render_unconfirmed

    with pytest.raises(RuntimeError, match="目录选择消息未确认渲染成功"):
        asyncio.run(
            handlers_module.run_cloud115_offline_submit(
                chat_id=10,
                user_id=20,
                urls=["magnet:?xt=urn:btih:abc"],
                wp_path_id_override=None,
                edit_message_id=91,
                job_id="job-handoff",
                on_anchor_handoff=handoffs.append,
            )
        )

    assert handoffs == []


def test_handlers_cloud115_offline_submit_returns_empty_input_contract(monkeypatch) -> None:
    handlers_module, _modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)

    result = asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=[],
            wp_path_id_override=None,
            edit_message_id=None,
            job_id="job-empty",
        )
    )

    assert result == {
        "job_id": "job-empty",
        "error_code": "empty_receipt",
        "messages": [],
        "processing_message_id": None,
        "terminal": True,
    }


def test_handlers_cloud115_offline_submit_uses_remaining_hard_budget_after_soft_timeout(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    wait_for_timeouts: list[float | None] = []

    class _FakeLoop:
        now = 0.0

        def time(self) -> float:
            return self.now

    fake_loop = _FakeLoop()

    async def _return_done(*args, **kwargs):
        return [modules["tg_bot.common.outmsg"].TgOutMessage.plain("done")]

    async def _fake_send_message_ret(chat_id: int, text: str):
        return 55

    async def _fake_edit_message(chat_id: int, message_id: int, text: str):
        return None

    async def _fake_wait_for(awaitable, timeout=None):
        wait_for_timeouts.append(timeout)
        if len(wait_for_timeouts) == 1:
            fake_loop.now += float(timeout or 0.0)
            raise asyncio.TimeoutError()
        return await awaitable

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "direct"

    def _settings():
        return type(
            "Settings",
            (),
            {
                "CLOUD115_OFFLINE_FLOW_TIMEOUT": 30.0,
                "TG_BUDGET_OFFLINE_MAX_SEC": 60.0,
                "TG_BUDGET_TOTAL_SEC": 20.0,
            },
        )()

    modules["ports.settings_provider"].get_settings = _settings
    handlers_module.get_settings = _settings
    modules["tg_bot.features.cloud115"].handle_cloud115_offline = _return_done
    handlers_module.tg_send_message_ret = _fake_send_message_ret
    handlers_module.tg_edit_message = _fake_edit_message
    monkeypatch.setattr(handlers_module.asyncio, "get_running_loop", lambda: fake_loop)
    monkeypatch.setattr(handlers_module.asyncio, "wait_for", _fake_wait_for)

    result = asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=None,
            job_id="job-budget",
        )
    )

    assert result["error_code"] is None
    assert wait_for_timeouts == [20.0, 10.0]


@pytest.mark.parametrize(
    ("error_code", "text"),
    [
        ("submit_failed", "❌ 离线提交失败：bad"),
        ("partial_failure", "⚠️ 离线提交部分失败：bad"),
    ],
)
def test_handlers_cloud115_offline_submit_propagates_status_result_contract(monkeypatch, error_code: str, text: str) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    edits: list[str] = []

    async def _legacy_handler_should_not_be_used(*_args, **_kwargs):
        raise AssertionError("app handler must consume handle_cloud115_offline_result when available")

    async def _return_status_result(*_args, **_kwargs):
        return SimpleNamespace(
            messages=[modules["tg_bot.common.outmsg"].TgOutMessage.plain(text)],
            error_code=error_code,
            terminal=True,
        )

    async def _fake_send_message_ret(chat_id: int, text: str):
        return 55

    async def _fake_edit_message(chat_id: int, message_id: int, text: str):
        edits.append(text)

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "direct"
    modules["tg_bot.features.cloud115"].handle_cloud115_offline = _legacy_handler_should_not_be_used
    modules["tg_bot.features.cloud115"].handle_cloud115_offline_result = _return_status_result
    handlers_module.tg_send_message_ret = _fake_send_message_ret
    handlers_module.tg_edit_message = _fake_edit_message

    result = asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=None,
            job_id=f"job-{error_code}",
        )
    )

    assert result["job_id"] == f"job-{error_code}"
    assert result["error_code"] == error_code
    assert result["terminal"] is True
    assert [message.text for message in result["messages"]] == [text]
    assert edits[-1] == text
