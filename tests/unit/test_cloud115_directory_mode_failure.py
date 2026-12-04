from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pytest

from core.exceptions.base import ConfigurationError
from integrations.cloud115 import client as cloud115_client
from ports.settings_provider import bind_settings_provider, reset_settings_provider
from tg_bot.app import handlers_cloud115
from tg_bot.callbacks.prefixes import CBPrefix
from tg_bot.common.session_manager import SessionManager
from tg_bot.features.cloud115 import offline_file_confirm


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [RuntimeError("Pool is closed"), ConfigurationError("Pool is closed"), sqlite3.OperationalError("database is locked")])
async def test_directory_mode_read_failure_never_submits(monkeypatch, error) -> None:
    submitted = []
    messages = []

    def unavailable(_user_id):
        raise error

    async def submit(**kwargs):
        submitted.append(kwargs)
        return {"error_code": None, "terminal": True}

    async def send(_chat_id, text):
        messages.append(text)
        return 123

    async def edit(_chat_id, _message_id, text):
        messages.append(text)
        return True

    monkeypatch.setattr(handlers_cloud115, "get_lixian_dir_pick_mode", unavailable)
    monkeypatch.setattr(handlers_cloud115, "_submit_without_path_picker", submit)
    monkeypatch.setattr(handlers_cloud115, "tg_send_message_ret", send)
    monkeypatch.setattr(handlers_cloud115, "tg_edit_message", edit)

    result = await handlers_cloud115.run_cloud115_offline_submit(
        chat_id=10, user_id=20, urls=["magnet:?xt=urn:btih:" + "a" * 40], wp_path_id_override=None, edit_message_id=123, job_id="job-mode"
    )

    assert submitted == []
    assert result["error_code"] == "directory_mode_unavailable"
    assert result["terminal"] is True
    assert any("未提交" in text and "目录" in text for text in messages)


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [OSError("unavailable"), ConfigurationError("Pool is closed"), sqlite3.OperationalError("database is locked")])
async def test_file_confirmation_directory_failure_never_submits(monkeypatch, error) -> None:
    submitted = []
    messages = []

    def unavailable(_user_id):
        raise error

    async def submit(**kwargs):
        submitted.append(kwargs)
        return []

    async def edit(_chat_id, _message_id, text):
        messages.append(text)
        return True

    monkeypatch.setattr(offline_file_confirm, "get_lixian_dir_pick_mode", unavailable)
    monkeypatch.setattr(offline_file_confirm, "_run_offline_submit_flow", submit)
    monkeypatch.setattr(offline_file_confirm, "tg_edit_message", edit)

    await offline_file_confirm._submit_offline_with_placeholder(chat_id=10, user_id=20, urls=["magnet:?xt=urn:btih:" + "a" * 40], message_id=123)

    assert submitted == []
    assert any("未提交" in text and "目录" in text for text in messages)


@pytest.mark.asyncio
@pytest.mark.no_state_isolation
@pytest.mark.parametrize("error_edit_result", [None, True], ids=["uncertain-edit", "edited"])
async def test_file_callback_directory_failure_delivers_final_receipt(monkeypatch, error_edit_result) -> None:
    calls = []
    messages = {123: "等待文件提交确认"}
    sdk_created = []
    sessions = SessionManager()
    binding = bind_settings_provider(lambda: SimpleNamespace(TG_SESSION_STORE="memory"))
    failure = "❌ 无法读取离线目录设置，本次未提交到 115。请稍后重新发送文件；如持续失败，请联系管理员检查数据库。"

    def unavailable(_user_id):
        raise OSError("directory settings unavailable")

    def sdk_factory(cookie):
        sdk_created.append(cookie)
        raise AssertionError("Directory read failure must not reach 115")

    async def answer(qid, text, *_args):
        calls.append(("answer", qid, text))

    async def processing(chat_id, message_id, text):
        calls.append(("processing", chat_id, message_id, text))
        messages[message_id] = text
        return True

    async def edit(chat_id, message_id, text):
        calls.append(("edit", chat_id, message_id, text))
        if error_edit_result is not None:
            messages[message_id] = text
        return error_edit_result

    async def send(chat_id, text, reply_markup=None):
        calls.append(("send", chat_id, text, reply_markup))
        messages[124] = text
        return 124

    async def delete(chat_id, message_id):
        calls.append(("delete", chat_id, message_id))
        messages.pop(message_id)

    monkeypatch.setattr(offline_file_confirm, "SESSION_MANAGER", sessions)
    monkeypatch.setattr(offline_file_confirm, "get_lixian_dir_pick_mode", unavailable)
    monkeypatch.setattr(cloud115_client, "_create_p115_sdk", sdk_factory)
    monkeypatch.setattr(offline_file_confirm, "tg_answer_callback", answer)
    monkeypatch.setattr(offline_file_confirm, "tg_edit_message_clear_kb", processing)
    monkeypatch.setattr(offline_file_confirm, "tg_edit_message", edit)
    monkeypatch.setattr(offline_file_confirm, "tg_send_message_ret", send)
    monkeypatch.setattr(offline_file_confirm, "tg_delete_message", delete)
    try:
        token = sessions.create(
            offline_file_confirm.FILE_SCOPE,
            chat_id=10,
            user_id=20,
            message_id=123,
            data={"urls": ["magnet:?xt=urn:btih:" + "a" * 40], "total": 1},
        )
        callback = {
            "id": "file-submit",
            "data": f"{CBPrefix.C115_FILE}submit:{token}",
            "from": {"id": 20},
            "message": {"message_id": 123, "chat": {"id": 10}},
        }

        await offline_file_confirm._process_115file_callback(callback)

        assert sdk_created == []
        assert sessions.get_item(offline_file_confirm.FILE_SCOPE, token, touch=False) is None
        assert calls[:3] == [
            ("answer", "file-submit", "开始提交"),
            ("processing", 10, 123, "🚀 开始提交离线任务：共 1 条（将自动去重）"),
            ("edit", 10, 123, failure),
        ]
        if error_edit_result is None:
            assert calls[3:] == [("send", 10, failure, None), ("delete", 10, 123)]
            assert messages == {124: failure}
        else:
            assert calls[3:] == []
            assert messages == {123: failure}
    finally:
        reset_settings_provider(binding)
