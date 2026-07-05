from __future__ import annotations

from typing import Any

import pytest

import tg_bot.app.router as app_router
import tg_bot.features.crawler.handlers as handlers
from crawler.plugins.source_metadata import build_sources_meta_from_config
from tg_bot.common.callback_codec import pack, unpack


def _callback(data: str) -> dict[str, Any]:
    return {
        "id": "cb-draft",
        "data": data,
        "message": {"message_id": 501, "chat": {"id": 1001, "type": "private"}},
        "from": {"id": 2002},
    }


def _callback_ops(reply_markup: dict[str, Any]) -> list[Any]:
    out: list[Any] = []
    for row in reply_markup.get("inline_keyboard", []):
        for button in row:
            data = button.get("callback_data")
            if data:
                out.append(unpack(data))
    return out


@pytest.fixture
def capture_tg(monkeypatch: pytest.MonkeyPatch) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]]:
    edits: list[dict[str, Any]] = []
    sends: list[dict[str, Any]] = []
    answers: list[tuple[str, str]] = []

    async def _capture_edit(chat_id: int, message_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup})

    async def _capture_send(chat_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        sends.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})

    async def _answer(cbid: str, text: str, *args: Any, **kwargs: Any) -> None:
        del args, kwargs
        answers.append((cbid, text))

    monkeypatch.setattr(handlers, "tg_edit_message_kb", _capture_edit)
    monkeypatch.setattr(handlers, "tg_send_message", _capture_send)
    monkeypatch.setattr(handlers, "tg_answer_callback", _answer)
    return edits, sends, answers


@pytest.mark.asyncio
async def test_plan_new_creates_default_draft_form(
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))

    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["mode"] == "create"
    assert draft["plan_id"] == ""
    assert draft["awaiting"] is None
    assert draft["data"] == {
        "name": "未命名计划",
        "enabled": True,
        "sources": ["sehuatang"],
        "sections": {},
        "keywords": [],
        "page_limit": 9,
        "freq": "manual",
    }
    assert "📝 采集计划表单" in edits[-1]["text"]
    assert "模式：新建" in edits[-1]["text"]
    assert "名称：未命名计划" in edits[-1]["text"]
    assert "保存/保存并执行将在下一步接入" not in edits[-1]["text"]
    assert "点下面按钮修改字段" in edits[-1]["text"]
    kb_text = str(edits[-1]["reply_markup"])
    assert "✏️ 名称" in kb_text
    assert "🔎 关键词" in kb_text
    assert "💾 保存" in kb_text
    section_ops = [op for op in _callback_ops(edits[-1]["reply_markup"]) if op.op == "plan_toggle_section"]
    expected_section = build_sources_meta_from_config(None)["sections_by_source"]["sehuatang"][0]
    assert any(op.params.get("source") == "sehuatang" and op.params.get("section") == expected_section for op in section_ops)


@pytest.mark.asyncio
async def test_plan_edit_initializes_draft_from_existing_plan(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        assert plan_id == "plan-1"
        return {
            "id": "plan-1",
            "name": "默认计划",
            "enabled": False,
            "sources": ["sehuatang", "t66y"],
            "sections": {"sehuatang": ["亚洲无码"]},
            "keywords": ["中文字幕", "4K"],
            "page_limit": 3,
            "freq": "daily",
        }

    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_edit", {"id": "plan-1"})))

    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["mode"] == "edit"
    assert draft["plan_id"] == "plan-1"
    assert draft["data"]["name"] == "默认计划"
    assert draft["data"]["enabled"] is False
    assert draft["data"]["sources"] == ["sehuatang", "t66y"]
    assert draft["data"]["sections"] == {"sehuatang": ["亚洲无码"]}
    assert draft["data"]["keywords"] == ["中文字幕", "4K"]
    assert draft["data"]["page_limit"] == 3
    assert draft["data"]["freq"] == "daily"
    assert "模式：编辑" in edits[-1]["text"]
    assert "名称：默认计划" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_plan_field_name_then_text_updates_name(
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "name"})))

    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["awaiting"] == "name"
    assert "请输入计划名称" in edits[-1]["text"]

    handled = await handlers.handle_plan_draft_text(chat_id=1001, user_id=2002, text="周末高清")

    assert handled is True
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["awaiting"] is None
    assert draft["data"]["name"] == "周末高清"
    assert "名称：周末高清" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_keywords_text_splits_words_and_dash_clears_keywords(
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "keywords"})))

    assert await handlers.handle_plan_draft_text(chat_id=1001, user_id=2002, text="中文字幕 4K 无码") is True
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["keywords"] == ["中文字幕", "4K", "无码"]
    assert "关键词：中文字幕, 4K, 无码" in edits[-1]["text"]

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "keywords"})))
    assert await handlers.handle_plan_draft_text(chat_id=1001, user_id=2002, text="-") is True
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["keywords"] == []
    assert "关键词：-" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_page_limit_buttons_and_custom_text_validation(
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_set_page_limit", {"value": "3"})))

    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["page_limit"] == 3
    assert "页数：3" in edits[-1]["text"]

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "page_limit"})))
    assert await handlers.handle_plan_draft_text(chat_id=1001, user_id=2002, text="abc") is True
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["awaiting"] == "page_limit"
    assert draft["data"]["page_limit"] == 3
    assert "页数必须是正整数" in edits[-1]["text"]

    assert await handlers.handle_plan_draft_text(chat_id=1001, user_id=2002, text="12") is True
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["awaiting"] is None
    assert draft["data"]["page_limit"] == 12
    assert "页数：12" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_page_limit_clamps_to_selected_source_capability(
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_toggle_source", {"source": "t66y"})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_toggle_source", {"source": "sehuatang"})))
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["sources"] == ["t66y"]

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_set_page_limit", {"value": "9"})))

    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["page_limit"] == 1
    assert "已按当前来源限制将页数调整为 1" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_frequency_and_source_toggle_keep_at_least_one_source(
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, answers = capture_tg
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_set_freq", {"value": "daily"})))
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["freq"] == "daily"
    assert "频率：daily" in edits[-1]["text"]

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_toggle_source", {"source": "t66y"})))
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["sources"] == ["sehuatang", "t66y"]
    assert "来源：sehuatang, t66y" in edits[-1]["text"]

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_toggle_source", {"source": "sehuatang"})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_toggle_source", {"source": "t66y"})))
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["sources"] == ["t66y"]
    assert any(text == "至少保留一个来源" for _cbid, text in answers)


@pytest.mark.asyncio
async def test_enabled_and_section_toggle_updates_draft(
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_toggle_enabled", {})))
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["enabled"] is False
    assert "状态：⏸️暂停" in edits[-1]["text"]

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_toggle_section", {"source": "sehuatang", "section": "亚洲无码"})))
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["sections"] == {"sehuatang": ["亚洲无码"]}
    assert "sehuatang：亚洲无码" in edits[-1]["text"]

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_toggle_section", {"source": "sehuatang", "section": "亚洲无码"})))
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["sections"] == {"sehuatang": []}
    assert "sehuatang：默认" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_cancel_text_clears_current_field_and_plan_cancel_removes_draft(
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "name"})))

    assert await handlers.handle_plan_draft_text(chat_id=1001, user_id=2002, text="/cancel") is True
    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["awaiting"] is None
    assert "已取消当前输入" in edits[-1]["text"]

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_cancel", {})))
    assert handlers._get_active_plan_draft_for_tg(1001, 2002) is None
    assert "已取消编辑采集计划" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_app_plain_text_router_gives_plan_draft_priority(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    _edits, _sends, _answers = capture_tg
    pending_password_calls: list[str] = []

    async def _pending_password(*, chat_id: int, user_id: int, text: str) -> None:
        del chat_id, user_id
        pending_password_calls.append(text)

    monkeypatch.setattr(app_router, "handle_plain_text_pending_password", _pending_password)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "name"})))

    await app_router.handle_plain_text(chat_id=1001, user_id=2002, text="路由改名")

    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["name"] == "路由改名"
    assert pending_password_calls == []

    await app_router.handle_plain_text(chat_id=1001, user_id=2002, text="普通文本")

    assert pending_password_calls == ["普通文本"]


@pytest.mark.asyncio
async def test_process_message_update_consumes_plan_draft_text_before_payload(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    import tg_bot.app.dispatch_message as dispatch_message

    _edits, _sends, _answers = capture_tg
    payload_calls: list[str] = []
    pending_rule_calls: list[str] = []

    monkeypatch.setattr(dispatch_message, "authorize_message_user", lambda **_kwargs: _async_true())
    monkeypatch.setattr(dispatch_message, "_handle_document_message", lambda **_kwargs: _async_false())
    monkeypatch.setattr(dispatch_message, "_handle_pending_rule_input", lambda **kwargs: _async_record_false(pending_rule_calls, kwargs["text"]))
    monkeypatch.setattr(dispatch_message, "dispatch_message_payload", lambda **kwargs: _async_record(payload_calls, kwargs["text"]))

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "name"})))

    await dispatch_message.process_message_update(
        update={"message": {"chat": {"id": 1001, "type": "private"}, "from": {"id": 2002}, "text": "https://example.invalid/计划名"}},
        ctx=type("Ctx", (), {"update_id": "draft-url", "settings": object()})(),
    )

    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["data"]["name"] == "https://example.invalid/计划名"
    assert draft["awaiting"] is None
    assert pending_rule_calls == []
    assert payload_calls == []


@pytest.mark.asyncio
async def test_process_message_update_does_not_consume_non_cancel_slash_command(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    import tg_bot.app.dispatch_message as dispatch_message

    _edits, _sends, _answers = capture_tg
    payload_calls: list[str] = []
    pending_rule_calls: list[str] = []

    monkeypatch.setattr(dispatch_message, "authorize_message_user", lambda **_kwargs: _async_true())
    monkeypatch.setattr(dispatch_message, "_handle_document_message", lambda **_kwargs: _async_false())
    monkeypatch.setattr(dispatch_message, "_handle_pending_rule_input", lambda **kwargs: _async_record_false(pending_rule_calls, kwargs["text"]))
    monkeypatch.setattr(dispatch_message, "dispatch_message_payload", lambda **kwargs: _async_record(payload_calls, kwargs["text"]))

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "name"})))

    await dispatch_message.process_message_update(
        update={"message": {"chat": {"id": 1001, "type": "private"}, "from": {"id": 2002}, "text": "/help"}},
        ctx=type("Ctx", (), {"update_id": "draft-help", "settings": object()})(),
    )

    draft = handlers._get_active_plan_draft_for_tg(1001, 2002)
    assert draft is not None
    assert draft["awaiting"] == "name"
    assert pending_rule_calls == ["/help"]
    assert payload_calls == ["/help"]


async def _async_true() -> bool:
    return True


async def _async_false() -> bool:
    return False


async def _async_record(target: list[str], value: str) -> None:
    target.append(value)


async def _async_record_false(target: list[str], value: str) -> bool:
    target.append(value)
    return False
