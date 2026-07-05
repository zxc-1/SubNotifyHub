from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

import tg_bot.features.crawler.handlers as handlers
from tg_bot.common.callback_codec import pack


def _build_callback(data: str, *, cb_id: str) -> dict[str, Any]:
    return {
        "id": cb_id,
        "data": data,
        "message": {"message_id": 501, "chat": {"id": 1001, "type": "private"}},
        "from": {"id": 2002},
    }


def _install_common(monkeypatch, *, deliver_calls, run_calls, slow: float = 0.05):
    async def _fake_send_message(chat_id, text, reply_markup=None):
        return None

    async def _fake_edit_message_kb(chat_id, message_id, text, reply_markup=None):
        return None

    async def _fake_answer(cb_id, text, *args, **kwargs):
        return None

    async def _fake_get_pool():
        return SimpleNamespace()

    async def _fake_get_item(pool, item_id):
        return {"id": item_id, "title": f"item-{item_id}", "magnet": "magnet:?xt=urn:btih:demo"}

    async def _fake_enqueue(pool, *, item, deliver_to):
        deliver_calls.append(item["id"])
        await asyncio.sleep(slow)
        return True, f"已投递 {item['id']}"

    async def _fake_show_item(**kwargs):
        return None

    monkeypatch.setattr(handlers, "tg_send_message", _fake_send_message)
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _fake_edit_message_kb)
    monkeypatch.setattr(handlers, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(handlers, "_get_pool", _fake_get_pool)
    monkeypatch.setattr(handlers, "_get_item", _fake_get_item)
    monkeypatch.setattr(handlers, "_enqueue_delivery", _fake_enqueue)
    monkeypatch.setattr(handlers, "_show_item", _fake_show_item)


@pytest.mark.asyncio
async def test_deliver_double_click_enqueues_once(monkeypatch: pytest.MonkeyPatch) -> None:
    deliver_calls: list[str] = []
    run_calls: list[int] = []
    _install_common(monkeypatch, deliver_calls=deliver_calls, run_calls=run_calls)

    data = pack("tgc:", "deliver", {"id": "abc", "to": "auto"})
    await asyncio.gather(
        handlers.process_crawler_callback(_build_callback(data, cb_id="cb-1")),
        handlers.process_crawler_callback(_build_callback(data, cb_id="cb-2")),
    )

    # Idempotency guard must prevent a second enqueue for the same item.
    assert deliver_calls == ["abc"]


@pytest.mark.asyncio
async def test_stale_run_button_does_not_call_run_once(monkeypatch: pytest.MonkeyPatch) -> None:
    deliver_calls: list[str] = []
    run_calls: list[int] = []
    edits: list[str] = []
    _install_common(monkeypatch, deliver_calls=deliver_calls, run_calls=run_calls)

    async def _capture_edit(chat_id, message_id, text, reply_markup=None):
        edits.append(str(text))

    import crawler.runtime as crawler_runtime

    async def _fake_run_once(_arg):
        run_calls.append(1)
        raise AssertionError("历史 tgc:run 按钮不得再触发 run_once(None)")

    monkeypatch.setattr(crawler_runtime, "run_once", _fake_run_once)
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _capture_edit)

    data = pack("tgc:", "run", {})
    await asyncio.gather(
        handlers.process_crawler_callback(_build_callback(data, cb_id="cb-3")),
        handlers.process_crawler_callback(_build_callback(data, cb_id="cb-4")),
    )

    assert run_calls == []
    assert edits == [
        "⚠️ 操作已失效，请重新打开 /crawler",
        "⚠️ 操作已失效，请重新打开 /crawler",
    ]
