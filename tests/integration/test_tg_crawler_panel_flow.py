from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

import tg_bot.features.crawler.handlers as handlers
from tg_bot.common.callback_codec import unpack


def _iter_buttons(reply_markup: dict[str, Any]) -> list[dict[str, Any]]:
    return [button for row in reply_markup["inline_keyboard"] for button in row]


def _find_button(
    reply_markup: dict[str, Any],
    op: str,
    *,
    expected_params: dict[str, str] | None = None,
    expected_absent: set[str] | None = None,
) -> dict[str, Any]:
    for button in _iter_buttons(reply_markup):
        decoded = unpack(button["callback_data"])
        if decoded.op != op:
            continue
        if expected_params is not None:
            assert decoded.params == {"v": "1", **expected_params}
        if expected_absent is not None:
            assert expected_absent.isdisjoint(decoded.params)
        return button
    raise AssertionError(f"未找到回调按钮: {op}")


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
async def test_crawler_panel_flow_matches_workflow_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.config as crawler_config
    import crawler.runtime as crawler_runtime

    trace = handlers.build_crawler_panel_trace()
    sent_messages: list[dict[str, Any]] = []
    edited_messages: list[dict[str, Any]] = []
    callback_answers: list[tuple[str, str]] = []
    observed_steps = ["panel"]
    delivery_calls: list[str] = []

    async def _fake_send_message(chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        sent_messages.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})

    async def _fake_send_message_ret(chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> int:
        sent_messages.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})
        return 501

    async def _fake_edit_message_kb(
        chat_id: int,
        message_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> None:
        edited_messages.append(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": reply_markup,
            }
        )

    async def _fake_answer_callback(cb_id: str, text: str) -> None:
        callback_answers.append((cb_id, text))

    async def _fake_get_pool() -> object:
        return object()

    async def _fake_search_items(
        pool: object,
        q: str,
        *,
        page: int = 0,
        recent_hours: int | None = None,
    ) -> list[dict[str, Any]]:
        return [
            {
                "item_id": "123",
                "article_id": 123,
                "tid": 9001,
                "title": "测试资源",
                "source": "sehuatang",
                "section": "main",
                "created_at": "2026-04-06 12:00",
            }
        ]

    async def _fake_get_item(pool: object, item_id: str) -> dict[str, Any]:
        return {
            "item_id": item_id,
            "article_id": int(item_id),
            "tid": 9001,
            "title": "测试资源",
            "source": "sehuatang",
            "section": "main",
            "category": "demo",
            "created_at": "2026-04-06 12:00",
            "file_size": "1GB",
            "detail_url": "https://example.com/item/123",
            "magnet": "magnet:?xt=urn:btih:demo123",
        }

    async def _fake_get_delivery_tasks(pool: object, item_id: str) -> list[dict[str, Any]]:
        return []

    async def _fake_enqueue_delivery(pool: object, *, item: dict[str, Any], deliver_to: str) -> tuple[bool, str]:
        delivery_calls.append(deliver_to)
        return True, f"已创建投递任务：{deliver_to} · /115"

    async def _fake_run_once(_state: object) -> dict[str, Any]:
        return {
            "planned": 1,
            "processed": 1,
            "failed": 0,
            "duration_s": 2,
            "stop_reason": "manual",
        }

    monkeypatch.setattr(handlers, "tg_send_message", _fake_send_message)
    monkeypatch.setattr(handlers, "tg_send_message_ret", _fake_send_message_ret)
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _fake_edit_message_kb)
    monkeypatch.setattr(handlers, "tg_answer_callback", _fake_answer_callback)
    monkeypatch.setattr(handlers, "_get_pool", _fake_get_pool)
    monkeypatch.setattr(handlers, "_search_items", _fake_search_items)
    monkeypatch.setattr(handlers, "_get_item", _fake_get_item)
    monkeypatch.setattr(handlers, "_get_delivery_tasks", _fake_get_delivery_tasks)
    monkeypatch.setattr(handlers, "_enqueue_delivery", _fake_enqueue_delivery)
    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            deliver_115_enabled=True,
            deliver_cd2_enabled=False,
            deliver_115_save_path="/115",
            deliver_cd2_save_path="",
            deliver_notify_enabled=True,
        ),
    )
    monkeypatch.setattr(crawler_runtime, "run_once", _fake_run_once)

    await handlers.handle_cmd_crawler(chat_id=1001, user_id=2002, chat_type="private", text="")

    panel_markup = sent_messages[-1]["reply_markup"]
    search_button = _find_button(
        panel_markup,
        "search",
        expected_params={"q": "", "p": "0", "rh": "24"},
        expected_absent={"id"},
    )

    await handlers.process_crawler_callback(_build_callback(search_button["callback_data"], cb_id="cb-search"))
    observed_steps.append("search")

    search_view = edited_messages[-1]
    assert "搜索结果" in search_view["text"] or "最近入库" in search_view["text"]
    deliver_button = _find_button(
        search_view["reply_markup"],
        "deliver",
        expected_params={"id": "123", "q": "", "p": "0", "rh": "24", "to": "115"},
    )

    await handlers.process_crawler_callback(_build_callback(deliver_button["callback_data"], cb_id="cb-deliver"))
    observed_steps.append("deliver")

    detail_view = edited_messages[-1]
    assert "条目详情" in detail_view["text"]
    run_button = _find_button(detail_view["reply_markup"], "run", expected_absent={"id", "q", "p", "rh"})

    await handlers.process_crawler_callback(_build_callback(run_button["callback_data"], cb_id="cb-run"))
    observed_steps.append("run")

    completion_view = edited_messages[-1]
    assert "立即执行完成" in completion_view["text"]
    panel_return = _find_button(completion_view["reply_markup"], "panel", expected_absent={"id", "q", "p", "rh"})

    await handlers.process_crawler_callback(_build_callback(panel_return["callback_data"], cb_id="cb-panel"))
    observed_steps.append("callback")

    assert trace["route"] == "crawler_panel"
    assert observed_steps == trace["steps"]
    assert delivery_calls == ["115"]
    assert callback_answers == [
        ("cb-search", "处理中…"),
        ("cb-deliver", "处理中…"),
        ("cb-run", "处理中…"),
        ("cb-panel", "处理中…"),
    ]
    assert "NSFW 交互面板" in sent_messages[-1]["text"]
