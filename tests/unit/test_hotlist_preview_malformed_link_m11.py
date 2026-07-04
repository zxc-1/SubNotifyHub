from __future__ import annotations

import pytest

from tg_bot.features.hotlist import ui_pages


@pytest.mark.asyncio
async def test_malformed_douban_link_gives_visible_message(monkeypatch) -> None:
    """M11: URL 通过豆瓣榜单判定但 extract_list_key 失败时，必须给可见提示而非静默 return。"""
    sent: list[tuple[int, str]] = []

    async def _send_ret(chat_id: int, text: str, *a, **k):
        sent.append((chat_id, text))
        return 999

    async def _false_async(*a, **k):
        return False

    monkeypatch.setattr(ui_pages, "_show_disabled_if_needed", _false_async)
    monkeypatch.setattr(ui_pages, "extract_list_key", lambda url: "")
    monkeypatch.setattr(ui_pages, "tg_send_message_ret", _send_ret)

    await ui_pages.show_hotlist_preview(
        chat_id=100,
        user_id=7,
        chat_type="private",
        url="https://www.douban.com/doulist/broken",
        message_id=None,
    )

    assert sent, "expected a visible message for a malformed douban list URL"
    assert any("无法识别" in t or "链接" in t for _c, t in sent)


@pytest.mark.asyncio
async def test_valid_key_skips_malformed_message(monkeypatch) -> None:
    """回归：正常 list_key 不触发'无法识别'提示（render 为 no-op，仅走到 key 之后）。"""
    sent: list[tuple[int, str]] = []

    async def _send_ret(chat_id: int, text: str, *a, **k):
        sent.append((chat_id, text))
        return 999

    async def _false_async(*a, **k):
        return False

    monkeypatch.setattr(ui_pages, "_show_disabled_if_needed", _false_async)
    monkeypatch.setattr(ui_pages, "extract_list_key", lambda url: "col_123")
    monkeypatch.setattr(ui_pages, "tg_send_message_ret", _send_ret)

    async def _noop_render(**k):
        return None

    monkeypatch.setattr(ui_pages, "_render_hotlist_panel_in_message", _noop_render)

    await ui_pages.show_hotlist_preview(chat_id=100, user_id=7, chat_type="private", url="https://www.douban.com/doulist/col_123", message_id=None)

    assert not any("无法识别" in t for _c, t in sent)
