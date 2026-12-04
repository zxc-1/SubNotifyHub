from __future__ import annotations

from typing import Any

import pytest

import tg_bot.features.mediahelp.handlers as handlers


def _iter_buttons(reply_markup: dict[str, Any]) -> list[dict[str, Any]]:
    return [button for row in reply_markup["inline_keyboard"] for button in row]


def _find_button(reply_markup: dict[str, Any], callback_data: str) -> dict[str, Any]:
    for button in _iter_buttons(reply_markup):
        if button["callback_data"] == callback_data:
            return button
    raise AssertionError(f"未找到回调按钮: {callback_data}")


def _build_callback(data: str, *, cb_id: str, message_id: int = 501) -> dict[str, Any]:
    return {
        "id": cb_id,
        "data": data,
        "message": {
            "message_id": message_id,
            "chat": {
                "id": 1001,
                "type": "private",
            },
        },
        "from": {
            "id": 2002,
        },
    }


@pytest.mark.asyncio
async def test_mediahelp_menu_flow_matches_workflow_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    trace = handlers.build_mediahelp_workflow_trace()
    sent_messages: list[dict[str, Any]] = []
    edited_messages: list[dict[str, Any]] = []
    callback_answers: list[tuple[str, str]] = []
    dir_browser_calls: list[tuple[int, int, int | None]] = []
    execute_calls: list[str] = []
    observed_steps: list[str] = []
    observed_actions: list[str] = []
    prefix = handlers._menu_cb_prefix()

    async def _fake_send_message(chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        sent_messages.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})

    async def _fake_edit_message_kb(
        chat_id: int,
        message_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> bool:
        edited_messages.append(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": reply_markup,
            }
        )
        # 和真实接口一样：确认编辑成功返回 True（返回 None 表示说不准，最终回执会改发一条）
        return True

    async def _fake_answer_callback(cb_id: str, text: str) -> None:
        callback_answers.append((cb_id, text))

    async def _fake_refresh_sub_cache(*, force: bool = False) -> None:
        assert force is False

    async def _fake_start_dir_browser(chat_id: int, user_id: int, *, edit_message_id: int | None = None) -> None:
        dir_browser_calls.append((chat_id, user_id, edit_message_id))

    async def _fake_execute_subscription(uuid: str) -> tuple[bool, str]:
        execute_calls.append(uuid)
        return True, "ok"

    async def _fake_ensure_sub_title(_ent: dict[str, Any]) -> None:
        return None

    monkeypatch.setattr(handlers, "have_token", lambda: True)
    monkeypatch.setattr(handlers, "refresh_sub_cache", _fake_refresh_sub_cache)
    monkeypatch.setattr(handlers, "tg_send_message", _fake_send_message)
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _fake_edit_message_kb)
    monkeypatch.setattr(handlers, "tg_answer_callback", _fake_answer_callback)
    monkeypatch.setattr(handlers, "_start_dir_browser", _fake_start_dir_browser)
    monkeypatch.setattr(handlers, "mh_execute_subscription", _fake_execute_subscription)
    monkeypatch.setattr(handlers, "_ensure_sub_title", _fake_ensure_sub_title)

    monkeypatch.setattr(
        handlers,
        "SUB_CACHE",
        {
            ("tv", 101): {"tmdb_id": 101, "uuid": "uuid-101", "name": "剧 A", "media_type": "tv", "year": 2024},
            ("movie", 101): {"tmdb_id": 101, "uuid": "uuid-movie-101", "name": "电影 A", "media_type": "movie", "year": 2024},
        },
    )

    await handlers.process_menu_callback(_build_callback(f"{prefix}act:sub:1", cb_id="cb-menu"))
    observed_steps.append("menu")

    menu_view = edited_messages[-1]
    assert "订阅列表" in menu_view["text"]
    detail_button = _find_button(menu_view["reply_markup"], f"{prefix}sub:t101:1")
    _find_button(menu_view["reply_markup"], f"{prefix}sub:m101:1")
    assert all(len(button["callback_data"].encode("utf-8")) <= 64 for button in _iter_buttons(menu_view["reply_markup"]))

    await handlers.process_menu_callback(_build_callback(detail_button["callback_data"], cb_id="cb-detail"))
    observed_steps.append("detail")

    detail_view = edited_messages[-1]
    assert "订阅详情" in detail_view["text"]
    assert "🔑 UUID：uuid-101" in detail_view["text"]
    select_dir_button = _find_button(detail_view["reply_markup"], f"{prefix}act:dir")
    run_button = _find_button(detail_view["reply_markup"], f"{prefix}run:t101")
    assert select_dir_button["text"] == "📁 修改默认目录"

    await handlers.process_menu_callback(_build_callback(run_button["callback_data"], cb_id="cb-run"))
    observed_actions.append("execute")

    await handlers.process_menu_callback(_build_callback(select_dir_button["callback_data"], cb_id="cb-dir"))
    observed_actions.append("change_default_dir")

    assert trace["route"] == "mediahelp_menu"
    assert observed_steps == trace["steps"]
    assert set(observed_actions) == set(trace["detail_actions"])
    assert dir_browser_calls == [(1001, 2002, 501)]
    assert execute_calls == ["uuid-101"]
    assert callback_answers == [
        ("cb-menu", ""),
        ("cb-run", "执行中…"),
        ("cb-dir", ""),
    ]
    assert sent_messages == []
    assert [msg["text"] for msg in edited_messages[-2:]] == [
        "▶️ 正在执行：101 …",
        "✅ 已触发执行",
    ]
    assert {msg["message_id"] for msg in edited_messages[-2:]} == {501}
