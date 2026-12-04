"""Duplicate decisions through real storage, generated buttons and callback flows.

Only Telegram I/O, the external 115 SDK and the session clock are replaced.
Dedup, callback guards, receipt templates, SQLite and SessionManager stay real.
"""

from __future__ import annotations

import asyncio
import copy
import socket
import sqlite3
import time
from collections.abc import Iterator
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from core.db.pool_manager import remove_sync_pool
from integrations.cloud115 import client as cloud115_client
from ports.settings_provider import bind_settings_provider, reset_settings_provider
from tg_bot.callbacks.prefixes import CBPrefix
from tg_bot.common import session_manager as session_module
from tg_bot.common.outmsg import TgOutMessage
from tg_bot.common.session_manager import SessionManager
from tg_bot.features.cloud115 import callback_flows, copy_link, dedup, offline_dedup_flow, templates

pytestmark = [pytest.mark.asyncio, pytest.mark.no_state_isolation]

CHAT, USER, MID = 11001, 22002, 33003
WP_PATH_ID = 44004
URL = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=Demo.Movie"
SUBMITTED_URL = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"


class _Telegram:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.messages: dict[tuple[int, int], TgOutMessage] = {}
        self.next_id = MID

    async def answer(self, qid: str, text: Any, show_alert: bool = False) -> None:
        self.calls.append(("answer", qid, str(text), show_alert))

    async def edit(self, chat_id: int, message_id: int, text: Any, reply_markup: Any = None) -> bool:
        self.calls.append(("edit", chat_id, message_id, str(text), copy.deepcopy(reply_markup)))
        self.messages[chat_id, message_id] = TgOutMessage(str(text), copy.deepcopy(reply_markup))
        return True

    async def clear(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("clear", chat_id, message_id))
        message = self.messages[chat_id, message_id]
        self.messages[chat_id, message_id] = TgOutMessage(message.text, {"inline_keyboard": []})

    async def send_ret(self, chat_id: int, text: Any, reply_markup: Any = None) -> int:
        self.next_id += 1
        self.calls.append(("send", chat_id, self.next_id, str(text), copy.deepcopy(reply_markup)))
        self.messages[chat_id, self.next_id] = TgOutMessage(str(text), copy.deepcopy(reply_markup))
        return self.next_id

    async def send(self, chat_id: int, text: Any, **kwargs: Any) -> None:
        await self.send_ret(chat_id, text, **kwargs)

    async def delete(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("delete", chat_id, message_id))
        self.messages.pop((chat_id, message_id), None)


class _SDK:
    def __init__(self) -> None:
        self.cookies: list[str] = []
        self.submissions: list[dict[str, Any]] = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()

    def create(self, cookie: str) -> _SDK:
        self.cookies.append(cookie)
        return self

    async def offline_add_url(self, payload: dict[str, Any], *, async_: bool) -> dict[str, Any]:
        assert async_ is True
        self.submissions.append(dict(payload))
        self.entered.set()
        await asyncio.wait_for(self.release.wait(), timeout=5)
        return {"state": True, "task_id": 77007, "name": "SDK response title"}


@dataclass
class _Lifecycle:
    db_path: Path
    tg: _Telegram
    sdk: _SDK
    sessions: SessionManager
    clock: SimpleNamespace

    def rows(self, sql: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        with sqlite3.connect(self.db_path) as connection:
            return connection.execute(sql, parameters).fetchall()

    def copy_session(self, message: TgOutMessage) -> dict[str, Any]:
        data = _button(message, CBPrefix.C115_COPY)
        token = data.removeprefix(CBPrefix.C115_COPY)
        row = import_module("tg_bot.storage.tables.sessions").get_session("115copy", token)
        assert row is not None
        return row


@pytest.fixture
def lifecycle(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[_Lifecycle]:
    db_path = tmp_path / "tg_bot.db"
    settings = SimpleNamespace(
        TG_BOT_DB_PATH=str(db_path),
        TG_SESSION_STORE="sqlite",
        CLOUD115_COOKIE="UID=synthetic; CID=synthetic; SEID=synthetic",
    )
    binding = bind_settings_provider(lambda: settings)
    tg, sdk = _Telegram(), _SDK()
    clock = SimpleNamespace(now=time.time())
    sessions = SessionManager()
    monkeypatch.setattr(sessions, "_now", lambda: clock.now)
    monkeypatch.setattr(session_module, "SESSION_MANAGER", sessions)
    monkeypatch.setattr(templates, "SESSION_MANAGER", sessions)
    monkeypatch.setattr(copy_link, "SESSION_MANAGER", sessions)
    session_table = import_module("tg_bot.storage.tables.sessions")
    monkeypatch.setattr(session_table, "time", SimpleNamespace(time=lambda: clock.now))
    storage_db = import_module("tg_bot.storage.db")
    monkeypatch.setattr(storage_db, "_DB_INITIALIZED", False)
    monkeypatch.setattr(storage_db, "_DB_INITIALIZED_FOR", "")
    monkeypatch.setattr(dedup, "_HANDLED", {})
    monkeypatch.setattr(cloud115_client, "_create_p115_sdk", sdk.create)
    tg_api = import_module("ports.tg_bot_api")
    for name, method in (
        ("tg_answer_callback", tg.answer),
        ("tg_edit_message_kb", tg.edit),
        ("tg_clear_keyboard", tg.clear),
        ("tg_send_message_ret", tg.send_ret),
        ("tg_send_message", tg.send),
        ("tg_delete_message", tg.delete),
    ):
        monkeypatch.setattr(tg_api, name, method)

    def reject_network(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("This integration test must not open a network connection")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    monkeypatch.setattr(socket.socket, "connect_ex", reject_network)
    try:
        yield _Lifecycle(db_path, tg, sdk, sessions, clock)
    finally:
        remove_sync_pool(str(db_path))
        reset_settings_provider(binding)


def _button(message: TgOutMessage, prefix: str) -> str:
    assert message.reply_markup is not None
    return next(
        button["callback_data"] for row in message.reply_markup["inline_keyboard"] for button in row if button.get("callback_data", "").startswith(prefix)
    )


def _callback(data: str, qid: str, *, chat_id: int = CHAT, user_id: int = USER) -> dict[str, Any]:
    return {"id": qid, "data": data, "from": {"id": user_id}, "message": {"message_id": MID, "chat": {"id": chat_id}}}


async def _tap(data: str, qid: str, *, chat_id: int = CHAT, user_id: int = USER) -> None:
    handler = callback_flows._process_115copy_callback if data.startswith(CBPrefix.C115_COPY) else callback_flows._process_115dup_callback
    await asyncio.wait_for(handler(_callback(data, qid, chat_id=chat_id, user_id=user_id)), timeout=10)


async def _duplicate_prompt(env: _Lifecycle) -> TgOutMessage:
    kwargs = {
        "urls": [URL],
        "chat_id": CHAT,
        "user_id": USER,
        "label": "验收目录",
        "dup_persistent": True,
        "dup_window_min": 0,
        "dup_cb_prefix": CBPrefix.C115_DUP,
        "wp_path_id_override": WP_PATH_ID,
    }
    first = await offline_dedup_flow.apply_dedup(**kwargs)
    assert first.filtered == [URL]
    second = await offline_dedup_flow.apply_dedup(**kwargs)
    assert second.filtered == []
    assert second.skipped == [URL]
    third = await offline_dedup_flow.apply_dedup(**kwargs)
    assert third.filtered == []
    assert len(third.prompt_infos) == 1
    assert third.early_msgs is not None and len(third.early_msgs) == 1
    prompt = third.early_msgs[0]
    assert "检测到重复离线链接（第3次）" in prompt.text
    force = _button(prompt, f"{CBPrefix.C115_DUP}force:")
    token = force.rsplit(":", 1)[1]
    assert env.rows("SELECT token, chat_id, user_id, url, wp_path_id, cnt FROM pending_offline_dup") == [(token, CHAT, USER, URL, WP_PATH_ID, 3)]
    assert env.rows("SELECT cnt FROM offline_seen") == [(3,)]
    session = env.copy_session(prompt)
    assert (session["chat_id"], session["user_id"], session["data"]) == (CHAT, USER, {"url": URL})
    env.tg.messages[CHAT, MID] = copy.deepcopy(prompt)
    return prompt


def _assert_final_receipt(env: _Lifecycle, status: str) -> TgOutMessage:
    receipt = env.tg.messages[CHAT, MID]
    assert status in receipt.text
    assert "🧩 类型：MAGNET" in receipt.text
    assert f"uid={USER}" in receipt.text
    assert _button(receipt, CBPrefix.C115_COPY)
    assert all(not button.get("callback_data", "").startswith(CBPrefix.C115_DUP) for row in receipt.reply_markup["inline_keyboard"] for button in row)
    assert env.rows("SELECT token FROM pending_offline_dup") == []
    return copy.deepcopy(receipt)


async def test_concurrent_force_and_late_force_submit_once_and_preserve_receipt(lifecycle: _Lifecycle) -> None:
    env = lifecycle
    prompt = await _duplicate_prompt(env)
    force = _button(prompt, f"{CBPrefix.C115_DUP}force:")
    env.sdk.release.clear()
    submitting = asyncio.create_task(_tap(force, "first"))
    try:
        await asyncio.wait_for(env.sdk.entered.wait(), timeout=5)
        await _tap(force, "concurrent")
        assert ("answer", "concurrent", "处理中，请勿重复点击", False) in env.tg.calls
        assert env.sdk.submissions == [{"url": SUBMITTED_URL, "wp_path_id": WP_PATH_ID}]
        assert len(env.rows("SELECT token FROM pending_offline_dup")) == 1
    finally:
        env.sdk.release.set()
        await submitting

    receipt = _assert_final_receipt(env, "✅ 已提交离线任务（强制）")
    assert "SDK response title" in receipt.text
    assert "id=77007" in receipt.text
    calls_before = len(env.tg.calls)
    await _tap(force, "late")
    assert env.tg.calls[calls_before:] == [("answer", "late", "已处理过，无需再点", False)]
    assert env.tg.messages[CHAT, MID] == receipt
    assert env.sdk.submissions == [{"url": SUBMITTED_URL, "wp_path_id": WP_PATH_ID}]
    assert len(env.sdk.cookies) == 1


async def test_skip_then_late_force_never_submits_or_replaces_receipt(lifecycle: _Lifecycle) -> None:
    env = lifecycle
    prompt = await _duplicate_prompt(env)
    await _tap(_button(prompt, f"{CBPrefix.C115_DUP}skip:"), "skip")
    receipt = _assert_final_receipt(env, "⏭️ 已跳过重复链接")
    calls_before = len(env.tg.calls)

    await _tap(_button(prompt, f"{CBPrefix.C115_DUP}force:"), "late")

    assert env.tg.calls[calls_before:] == [("answer", "late", "已处理过，无需再点", False)]
    assert env.tg.messages[CHAT, MID] == receipt
    assert env.sdk.submissions == []
    assert env.sdk.cookies == []


@pytest.mark.parametrize(("chat_id", "user_id"), [(CHAT, USER + 1), (CHAT + 1, USER)], ids=["other-user", "other-chat"])
async def test_foreign_duplicate_click_preserves_owner_row_and_session(lifecycle: _Lifecycle, chat_id: int, user_id: int) -> None:
    env = lifecycle
    prompt = await _duplicate_prompt(env)
    force = _button(prompt, f"{CBPrefix.C115_DUP}force:")
    pending_before = env.rows("SELECT * FROM pending_offline_dup")
    session_before = env.copy_session(prompt)
    calls_before = len(env.tg.calls)

    await _tap(force, "foreign", chat_id=chat_id, user_id=user_id)

    assert env.tg.calls[calls_before:] == [("answer", "foreign", "无权限", False)]
    assert env.tg.messages[CHAT, MID] == prompt
    assert env.rows("SELECT * FROM pending_offline_dup") == pending_before
    assert env.copy_session(prompt) == session_before
    assert env.sdk.submissions == []
    assert env.sdk.cookies == []

    await _tap(force, "owner")

    _assert_final_receipt(env, "✅ 已提交离线任务（强制）")
    assert env.sdk.submissions == [{"url": SUBMITTED_URL, "wp_path_id": WP_PATH_ID}]


async def test_receipt_copy_authorization_and_fixed_day_expiry_preserve_receipt(lifecycle: _Lifecycle) -> None:
    env = lifecycle
    prompt = await _duplicate_prompt(env)
    await _tap(_button(prompt, f"{CBPrefix.C115_DUP}force:"), "force")
    receipt = _assert_final_receipt(env, "✅ 已提交离线任务（强制）")
    copy_data = _button(receipt, CBPrefix.C115_COPY)
    session_before = env.copy_session(receipt)
    assert session_before["ttl_sec"] == 24 * 3600
    assert session_before["sliding"] is False
    # Evict the memory cache so the callback reloads the generated copy session from SQLite.
    env.sessions._items.clear()
    calls_before = len(env.tg.calls)

    await _tap(copy_data, "foreign-copy", user_id=USER + 1)

    assert env.tg.calls[calls_before:] == [("answer", "foreign-copy", "无权限", True)]
    assert env.copy_session(receipt) == session_before
    assert env.tg.messages[CHAT, MID] == receipt
    env.clock.now = session_before["exp_ts"] - 1
    calls_before = len(env.tg.calls)

    await _tap(copy_data, "owner-copy")

    assert env.tg.calls[calls_before:] == [
        ("answer", "owner-copy", "已发送", False),
        ("send", CHAT, MID + 1, f"🔗 复制链接：\n{URL}", None),
    ]
    assert env.copy_session(receipt) == session_before
    assert env.tg.messages[CHAT, MID] == receipt
    env.clock.now = session_before["exp_ts"] + 1
    calls_before = len(env.tg.calls)

    await _tap(copy_data, "expired-copy")

    assert env.tg.calls[calls_before:] == [("answer", "expired-copy", "复制按钮已过期：链接就在这条消息里，长按正文复制", True)]
    assert env.tg.messages[CHAT, MID] == receipt
    assert env.sdk.submissions == [{"url": SUBMITTED_URL, "wp_path_id": WP_PATH_ID}]
