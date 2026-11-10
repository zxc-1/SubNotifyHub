from __future__ import annotations

import asyncio
import copy
import socket
import sqlite3
from collections.abc import Coroutine, Iterator
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from core.cache import persist_cache
from core.db.pool_manager import remove_sync_pool
from integrations.cloud115 import client as cloud115_client
from ports.settings_provider import bind_settings_provider, reset_settings_provider
from tg_bot.app import router
from tg_bot.callbacks.prefixes import CBPrefix
from tg_bot.common import job_callbacks, session_manager
from tg_bot.common.outmsg import TgOutMessage
from tg_bot.common.parser import parse_incoming_text
from tg_bot.common.session_manager import SessionManager
from tg_bot.features import http_other
from tg_bot.features.cloud115 import templates
from tg_bot.features.http_other import http_other_usecase

pytestmark = [pytest.mark.asyncio, pytest.mark.no_state_isolation]

TORRENTS = [f"https://webtorrent.io/torrents/{name}.torrent" for name in ("big-buck-bunny", "sintel", "tears-of-steel", "cosmos-laundromat", "wired-cd")]
CHAT, USER, MID = 10, 20, 101


class _Telegram:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.messages: dict[tuple[int, int], TgOutMessage] = {}
        self.next_id = MID - 1

    async def send(self, chat_id: int, text: Any, reply_markup: Any = None) -> int:
        self.next_id += 1
        self.calls.append(("send", chat_id, self.next_id, str(text), copy.deepcopy(reply_markup)))
        self.messages[chat_id, self.next_id] = TgOutMessage(str(text), copy.deepcopy(reply_markup))
        return self.next_id

    async def edit(self, chat_id: int, message_id: int, text: Any, reply_markup: Any = None) -> bool:
        self.calls.append(("edit", chat_id, message_id, str(text), copy.deepcopy(reply_markup)))
        self.messages[chat_id, message_id] = TgOutMessage(str(text), copy.deepcopy(reply_markup))
        return True

    async def edit_clear(self, chat_id: int, message_id: int, text: Any) -> bool:
        return await self.edit(chat_id, message_id, text)

    async def answer(self, qid: str, text: Any, show_alert: bool = False) -> None:
        self.calls.append(("answer", qid, str(text), show_alert))

    async def clear(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("clear", chat_id, message_id))
        message = self.messages[chat_id, message_id]
        self.messages[chat_id, message_id] = TgOutMessage(message.text, {"inline_keyboard": []})

    async def delete(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("delete", chat_id, message_id))
        self.messages.pop((chat_id, message_id), None)


class _SDK:
    def __init__(self) -> None:
        self.cookies: list[str] = []
        self.submitted: list[dict[str, Any]] = []

    def create(self, cookie: str) -> _SDK:
        self.cookies.append(cookie)
        return self

    async def offline_add_url(self, payload: dict[str, Any], *, async_: bool) -> dict[str, Any]:
        assert async_ is True
        self.submitted.append(dict(payload))
        return {"state": True, "task_id": 600 + len(self.submitted), "name": "Synthetic torrent"}


@dataclass
class _Flow:
    db_path: Path
    settings: SimpleNamespace
    sessions: SessionManager
    tg: _Telegram
    sdk: _SDK
    scheduled: list[Coroutine[Any, Any, Any]]

    def rows(self, sql: str) -> list[tuple[Any, ...]]:
        with sqlite3.connect(self.db_path) as connection:
            return connection.execute(sql).fetchall()


@pytest.fixture
def flow(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[_Flow]:
    settings = SimpleNamespace(
        TG_BOT_DB_PATH=str(tmp_path / "tg_bot.db"),
        TG_SESSION_STORE="sqlite",
        TG_JOB_ENABLED=True,
        TG_BOT_FEATURES=[],
        CLOUD115_COOKIE="UID=synthetic; CID=synthetic; SEID=synthetic",
        CLOUD115_POLL_ON_SUBMIT=False,
    )
    binding = bind_settings_provider(lambda: settings)
    tg, sdk, sessions = _Telegram(), _SDK(), SessionManager()
    scheduled: list[Coroutine[Any, Any, Any]] = []
    monkeypatch.setattr(persist_cache, "get_settings", lambda: settings)
    monkeypatch.setattr(session_manager, "SESSION_MANAGER", sessions)
    monkeypatch.setattr(http_other_usecase, "SESSION_MANAGER", sessions)
    monkeypatch.setattr(templates, "SESSION_MANAGER", sessions)
    storage_db = import_module("tg_bot.storage.db")
    monkeypatch.setattr(storage_db, "_DB_INITIALIZED", False)
    monkeypatch.setattr(storage_db, "_DB_INITIALIZED_FOR", "")
    monkeypatch.setattr(cloud115_client, "_create_p115_sdk", sdk.create)
    monkeypatch.setattr(http_other_usecase, "create_task_logged", lambda coro, **_kwargs: scheduled.append(coro))
    tg_api = import_module("ports.tg_bot_api")
    for name, method in (
        ("tg_send_message", tg.send),
        ("tg_send_message_ret", tg.send),
        ("tg_edit_message_kb", tg.edit),
        ("tg_edit_message_clear_kb", tg.edit_clear),
        ("tg_answer_callback", tg.answer),
        ("tg_clear_keyboard", tg.clear),
    ):
        monkeypatch.setattr(tg_api, name, method)
        monkeypatch.setattr(http_other_usecase, name, method)
    monkeypatch.setattr(tg_api, "tg_delete_message", tg.delete)
    monkeypatch.setattr(job_callbacks, "tg_answer_callback", tg.answer)
    monkeypatch.setattr(job_callbacks, "tg_clear_keyboard", tg.clear)
    monkeypatch.setattr(router, "tg_send_message", tg.send)

    def reject_network(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Torrent preview integration tests must not access the network")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    monkeypatch.setattr(socket.socket, "connect_ex", reject_network)
    try:
        yield _Flow(Path(settings.TG_BOT_DB_PATH), settings, sessions, tg, sdk, scheduled)
    finally:
        for coro in scheduled:
            coro.close()
        remove_sync_pool(settings.TG_BOT_DB_PATH)
        reset_settings_provider(binding)


def _button(message: TgOutMessage, prefix: str) -> str:
    assert message.reply_markup is not None
    return next(
        button["callback_data"] for row in message.reply_markup["inline_keyboard"] for button in row if button.get("callback_data", "").startswith(prefix)
    )


def _callback(data: str, qid: str = "callback", *, user_id: int = USER) -> dict[str, Any]:
    return {"id": qid, "data": data, "from": {"id": user_id}, "message": {"message_id": MID, "chat": {"id": CHAT}}}


async def _route(flow: _Flow, urls: list[str]) -> TgOutMessage:
    parsed = parse_incoming_text("\n".join(urls))
    await router.handle_url_sets(chat_id=CHAT, user_id=USER, chat_type="private", parsed=parsed)
    return flow.tg.messages[CHAT, MID]


async def _queue_job(flow: _Flow, urls: list[str]) -> tuple[str, str]:
    summary = await _route(flow, urls)
    preview_data = _button(summary, f"{CBPrefix.HTTP_OTHER}offline:")
    token = preview_data.rsplit(":", 1)[1]
    flow.sessions._items.clear()
    await http_other.process_http_other_callback(_callback(preview_data, "preview"))
    preview = flow.tg.messages[CHAT, MID]
    assert f"已勾选：{len(urls)}/{len(urls)}" in preview.text
    for url in urls:
        assert url.split("?", 1)[0].split("#", 1)[0] in preview.text
    assert flow.sdk.submitted == []
    assert flow.scheduled == []
    assert flow.rows("SELECT job_id FROM tg_job") == []

    await http_other.process_http_other_callback(_callback(_button(preview, f"{CBPrefix.HTTP_OTHER}commit:"), "commit"))

    cancel_data = _button(flow.tg.messages[CHAT, MID], f"{CBPrefix.JOB}cancel:")
    job_id = cancel_data.rsplit(":", 1)[1]
    job = job_callbacks.jobs_tbl.get_job(job_id)
    assert (job["chat_id"], job["user_id"], job["job_type"], job["status"]) == (CHAT, USER, "h_offline", "queued")
    assert job["payload"]["urls"] == urls
    assert job["payload"]["ask_each"] is False
    assert len(flow.scheduled) == 1
    assert flow.sessions.get_item("h", token, touch=False) is None
    assert flow.rows("SELECT token FROM tg_session WHERE scope='h'") == []
    return job_id, cancel_data


async def test_five_torrents_reach_real_preview_with_all_selected(flow: _Flow) -> None:
    summary = await _route(flow, TORRENTS)

    assert len(flow.tg.calls) == 1
    assert "链接汇总" in summary.text
    buttons = [b for row in summary.reply_markup["inline_keyboard"] for b in row]
    preview = next(b for b in buttons if "预览离线(5)" in b["text"])
    token = preview["callback_data"].split(":")[-1]
    item = flow.sessions.get_item("h", token, touch=False)
    assert item.data["urls"] == TORRENTS
    assert item.data["sel"] == [0, 1, 2, 3, 4]
    assert flow.rows("SELECT scope, token, chat_id, user_id FROM tg_session") == [("h", token, CHAT, USER)]


async def test_malformed_url_does_not_block_valid_torrent_preview(flow: _Flow, monkeypatch: pytest.MonkeyPatch) -> None:
    warnings = []
    monkeypatch.setattr(router.biz, "warn_once", lambda message, **fields: warnings.append((message, fields)))
    summary = await _route(flow, [TORRENTS[0], "https://[invalid/file.torrent"])

    assert len(flow.tg.calls) == 1
    assert "链接汇总" in summary.text
    token = _button(summary, f"{CBPrefix.HTTP_OTHER}offline:").rsplit(":", 1)[1]
    assert flow.sessions.get_item("h", token, touch=False).data["urls"] == [TORRENTS[0]]
    assert flow.sdk.submitted == []
    assert len(warnings) == 1
    assert warnings[0][1]["reason"] == "ValueError"
    assert "https://" not in repr(warnings)
    assert "[invalid" not in repr(warnings)


@pytest.mark.parametrize("url", ["https://example.com/page", "https://example.com/page?name=file.torrent", "https://example.com/file.torrent.html"])
async def test_normal_web_pages_keep_existing_fallback(flow: _Flow, url: str) -> None:
    message = await _route(flow, [url])

    assert len(flow.tg.calls) == 1
    assert "仅检测到网页链接" in message.text
    assert flow.scheduled == []


async def test_five_torrent_preview_commit_then_cancel_before_job_start(flow: _Flow) -> None:
    job_id, cancel_data = await _queue_job(flow, TORRENTS)
    calls_before = len(flow.tg.calls)

    await job_callbacks.on_job_callback(_callback(cancel_data, "cancel"))

    assert flow.tg.calls[calls_before:] == [
        ("answer", "cancel", job_callbacks.CANCEL_REQUESTED_TEXT, False),
        ("clear", CHAT, MID),
    ]
    assert job_callbacks.jobs_tbl.get_job(job_id)["cancel_requested"] is True
    assert flow.sdk.cookies == []
    assert flow.sdk.submitted == []

    await asyncio.wait_for(flow.scheduled.pop(), timeout=10)

    assert flow.rows("SELECT status, cancel_requested, progress FROM tg_job") == [("cancelled", 1, 1.0)]
    receipt = copy.deepcopy(flow.tg.messages[CHAT, MID])
    assert receipt.text == "✅ 已取消：没有提交任何链接"
    assert not receipt.reply_markup
    assert flow.sdk.cookies == []
    assert flow.sdk.submitted == []
    calls_before = len(flow.tg.calls)

    await job_callbacks.on_job_callback(_callback(cancel_data, "late-cancel"))

    assert flow.tg.calls[calls_before:] == [("answer", "late-cancel", "任务已结束，无需取消", False)]
    assert flow.tg.messages[CHAT, MID] == receipt


async def test_completed_job_late_cancel_preserves_real_copy_button(flow: _Flow) -> None:
    urls = [TORRENTS[0] + "?download=1#source"]
    job_id, cancel_data = await _queue_job(flow, urls)

    await asyncio.wait_for(flow.scheduled.pop(), timeout=10)

    assert flow.sdk.submitted == [{"url": urls[0]}]
    job_before = job_callbacks.jobs_tbl.get_job(job_id)
    assert job_before["status"] == "done"
    assert job_before["result"] == {"messages": 1}
    assert job_before["cancel_requested"] is False
    receipt = copy.deepcopy(flow.tg.messages[CHAT, MID])
    assert "✅ 已提交离线任务" in receipt.text
    copy_data = _button(receipt, CBPrefix.C115_COPY)
    token = copy_data.removeprefix(CBPrefix.C115_COPY)
    assert flow.sessions.get_item("115copy", token, touch=False).data == {"url": urls[0]}
    assert flow.rows("SELECT token FROM tg_session WHERE scope='115copy'") == [(token,)]
    calls_before = len(flow.tg.calls)

    await job_callbacks.on_job_callback(_callback(cancel_data, "late-cancel"))

    assert flow.tg.calls[calls_before:] == [("answer", "late-cancel", "任务已结束，无需取消", False)]
    assert flow.tg.messages[CHAT, MID] == receipt
    assert job_callbacks.jobs_tbl.get_job(job_id) == job_before
    assert flow.sdk.submitted == [{"url": urls[0]}]


async def test_consumed_rapid_share_does_not_emit_duplicate_summary_or_fallback(flow: _Flow, monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.rapid import handlers as rapid_handlers

    flow.settings.TG_BOT_FEATURES = ["tg_bot.features.rapid"]
    probes: list[tuple[str, Any]] = []
    rapid_url = "https://pan.quark.cn/s/abcdef123456"

    async def probe(url: str, *, password: Any = None) -> SimpleNamespace:
        probes.append((url, password))
        return SimpleNamespace(ok=False, error_code="NETDISK_RAPID_DISABLED")

    monkeypatch.setattr(rapid_handlers, "probe_rapid_share", probe)
    monkeypatch.setattr(rapid_handlers, "tg_send_message", flow.tg.send)
    message = await _route(flow, [rapid_url])

    assert probes == [(rapid_url, None)]
    assert len(flow.tg.calls) == 1
    assert "NETDISK_RAPID_DISABLED" in message.text
    assert "链接汇总" not in message.text
    assert "仅检测到网页链接" not in message.text
    assert flow.scheduled == []
    assert flow.sdk.submitted == []
