from __future__ import annotations

"""Share feature: UI rendering helpers."""

from typing import Any, Dict

from ..mediahelp.views import kb_back_to_link
from ports.tg_bot_api import tg_edit_message_kb


async def render_link_help_view(chat_id: int, user_id: int, message_id: int, act: str) -> None:
    """Render help view for link-related actions (bind/map/unbind).

    This is a v1.7.46+ menu helper; kept for compatibility.
    """
    from ..mediahelp.views import kb_back_to_link  # local import to avoid cycles

    act = (act or "").strip().lower()
    if act == "bind_help":
        text = (
            "🔗 **绑定分享与 TMDB**\n\n"
            "把 115 分享和 TMDB 关联起来，之后同一个分享码再次提交时会直接走绑定。\n\n"
            "用法示例：\n"
            "- 先发分享链接：`https://115.com/s/xxxx`\\n"
            "- 再发 TMDB：`https://www.themoviedb.org/movie/123` 或 `tmdb:123`\\n\n"
            "也可以直接一条消息：`分享链接 + 空格 + TMDB 链接`"
        )
    elif act == "map_help":
        text = (
            "🗺️ **查看绑定**\n\n"
            "查询某个分享码绑定的 TMDB：\n"
            "- `/map <share_code>`\n\n"
            "例如：`/map abcdEFG`"
        )
    elif act == "unbind_help":
        text = (
            "🧹 **解除绑定**\n\n"
            "解除某个分享码的绑定：\n"
            "- `/unbind <share_code>`\n\n"
            "例如：`/unbind abcdEFG`"
        )
    else:
        text = "帮助：未知操作"

    await tg_edit_message_kb(chat_id, message_id, text, kb_back_to_link())


