from __future__ import annotations

from typing import Any

import pytest

import tg_bot.features.crawler.handlers as handlers
from tg_bot.common.callback_codec import pack


def _callback(data: str) -> dict[str, Any]:
    return {
        "id": "cb-plan",
        "data": data,
        "message": {"message_id": 501, "chat": {"id": 1001, "type": "private"}},
        "from": {"id": 2002},
    }


@pytest.fixture
def capture_tg(monkeypatch: pytest.MonkeyPatch) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    edits: list[dict[str, Any]] = []
    answers: list[tuple[str, str]] = []

    async def _capture_edit(chat_id: int, message_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup})

    async def _answer(cbid: str, text: str, *args: Any, **kwargs: Any) -> None:
        del args, kwargs
        answers.append((cbid, text))

    monkeypatch.setattr(handlers, "tg_edit_message_kb", _capture_edit)
    monkeypatch.setattr(handlers, "tg_answer_callback", _answer)
    return edits, answers


@pytest.mark.asyncio
async def test_plan_list_renders_plan_summary_and_detail_buttons(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _answers = capture_tg

    async def _list_plans() -> list[dict[str, Any]]:
        return [
            {
                "id": "plan-1",
                "name": "默认计划",
                "enabled": True,
                "sources": ["sehuatang"],
                "keywords": ["中文字幕", "4K"],
                "page_limit": 9,
                "freq": "daily",
                "last_run_at": "2026-07-05T03:00:00",
            },
            {
                "id": "plan-2",
                "name": "x1080x 周更",
                "enabled": False,
                "sources": ["x1080x"],
                "keywords": [],
                "page_limit": 3,
                "freq": "manual",
                "last_run_at": None,
            },
        ]

    monkeypatch.setattr(handlers, "_list_plans_for_tg", _list_plans, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plans", {})))

    assert edits
    text = edits[-1]["text"]
    kb_text = str(edits[-1]["reply_markup"])
    assert "📋 采集计划" in text
    assert "1. 默认计划 ✅" in text
    assert "来源：sehuatang" in text
    assert "关键词：中文字幕, 4K" in text
    assert "频率：daily" in text
    assert "2. x1080x 周更 ⏸️" in text
    assert "📄 默认计划" in kb_text
    assert "📄 x1080x 周更" in kb_text
    assert "➕ 新建计划" in kb_text


@pytest.mark.asyncio
async def test_plan_detail_renders_actions(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _answers = capture_tg

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        assert plan_id == "plan-1"
        return {
            "id": "plan-1",
            "name": "默认计划",
            "enabled": True,
            "sources": ["sehuatang", "t66y"],
            "sections": {"sehuatang": ["亚洲无码", "亚洲有码"], "t66y": []},
            "keywords": ["中文字幕", "4K"],
            "page_limit": 9,
            "freq": "daily",
            "last_run_at": "2026-07-05T03:00:00",
            "last_run_summary": {"saved": 12, "jobs_failed": 0},
        }

    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan", {"id": "plan-1"})))

    assert edits
    text = edits[-1]["text"]
    kb_text = str(edits[-1]["reply_markup"])
    assert "📄 默认计划" in text
    assert "状态：✅启用" in text
    assert "来源：sehuatang, t66y" in text
    assert "sehuatang：亚洲无码, 亚洲有码" in text
    assert "关键词：中文字幕, 4K" in text
    assert "页数：9" in text
    assert "频率：daily" in text
    assert "最近结果：success · 12 条" in text
    assert "▶️ 执行" in kb_text
    assert "✏️ 编辑" in kb_text
    assert "⏸️ 暂停" in kb_text
    assert "🗑️ 删除" in kb_text


@pytest.mark.asyncio
async def test_plan_toggle_updates_enabled_and_refreshes_detail(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _answers = capture_tg
    updates: list[tuple[str, bool]] = []

    async def _set_enabled(plan_id: str, enabled: bool) -> None:
        updates.append((plan_id, enabled))

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, "name": "默认计划", "enabled": False, "sources": ["sehuatang"], "keywords": [], "page_limit": 9}

    monkeypatch.setattr(handlers, "_set_plan_enabled_for_tg", _set_enabled, raising=False)
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_toggle", {"id": "plan-1", "enabled": "false"})))

    assert updates == [("plan-1", False)]
    assert edits
    assert "状态：⏸️暂停" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_plan_delete_requires_confirmation_before_deleting(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _answers = capture_tg
    deletes: list[str] = []

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, "name": "默认计划", "enabled": True, "sources": ["sehuatang"], "keywords": [], "page_limit": 9}

    async def _delete_plan(plan_id: str) -> None:
        deletes.append(plan_id)

    async def _list_plans() -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)
    monkeypatch.setattr(handlers, "_delete_plan_for_tg", _delete_plan, raising=False)
    monkeypatch.setattr(handlers, "_list_plans_for_tg", _list_plans, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_delete_confirm", {"id": "plan-1"})))

    assert deletes == []
    assert "确认删除采集计划？" in edits[-1]["text"]
    assert "🗑️ 确认删除" in str(edits[-1]["reply_markup"])

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_delete", {"id": "plan-1"})))

    assert deletes == ["plan-1"]
    assert "📋 采集计划" in edits[-1]["text"]
