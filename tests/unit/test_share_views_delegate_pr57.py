from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tg_bot.features.mediahelp import views as mediahelp_views
from tg_bot.features.share import views as share_views

ROOT = Path(__file__).resolve().parents[2]


def _read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def _get_function_source(relative_path: str, function_name: str) -> str:
    source = _read_source(relative_path)
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment
    raise AssertionError(f"函数不存在: {relative_path}::{function_name}")


def test_share_views_use_runtime_mediahelp_views_module() -> None:
    source = _read_source("tg_bot/features/share/views.py")
    func_source = _get_function_source("tg_bot/features/share/views.py", "render_link_help_view")

    assert "from ..mediahelp.views import kb_back_to_link" not in source
    assert "def _mediahelp_views_module()" in source
    assert "_mediahelp_views_module()" in func_source
    assert "mediahelp_views.kb_back_to_link()" in func_source


@pytest.mark.asyncio
async def test_render_link_help_view_uses_live_mediahelp_back_keyboard(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list[tuple[int, int, str, object]] = []
    live_keyboard = {"inline_keyboard": [[{"text": "live-back"}]]}

    async def fake_edit(chat_id: int, message_id: int, text: str, reply_markup=None):  # type: ignore[no-untyped-def]
        edits.append((chat_id, message_id, text, reply_markup))

    monkeypatch.setattr(share_views, "tg_edit_message_kb", fake_edit)
    monkeypatch.setattr(mediahelp_views, "kb_back_to_link", lambda: live_keyboard, raising=False)

    await share_views.render_link_help_view(42, 7, 11, "map_help")

    assert edits == [
        (
            42,
            11,
            "🗺️ **查看绑定**\n\n查询某个分享码绑定的 TMDB：\n- `/map <share_code>`\n\n例如：`/map abcdEFG`",
            live_keyboard,
        )
    ]
