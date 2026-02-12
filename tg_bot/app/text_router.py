from __future__ import annotations

from typing import Any, Dict

from .text_handlers import (
    handle_cloud115_offline,
    handle_cloud115_qrcode_login,
    handle_plain_text,
    handle_share,
    handle_share_need_tmdb,
    handle_url_sets,
)


async def handle_text(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    parsed: Dict[str, Any],
) -> bool:
    """Dispatch non-command parsed text kinds.

    Returns True if handled.
    """
    kind = str(parsed.get("kind") or "")

    if kind == "share_need_tmdb":
        await handle_share_need_tmdb(chat_id)
        return True

    if kind == "url_sets":
        await handle_url_sets(chat_id=chat_id, user_id=user_id, chat_type=chat_type, parsed=parsed)
        return True

    if kind == "share":
        await handle_share(chat_id=chat_id, user_id=user_id, chat_type=chat_type, parsed=parsed)
        return True

    if kind == "cloud115_offline":
        await handle_cloud115_offline(chat_id=chat_id, user_id=user_id, chat_type=chat_type, parsed=parsed)
        return True

    if kind == "cloud115_qrcode_login":
        await handle_cloud115_qrcode_login(chat_id=chat_id, user_id=user_id)
        return True

    # Plain text: keep silent by default, but allow opt-in behaviors
    # (e.g. pending share password reply).
    if kind == "text":
        await handle_plain_text(chat_id=chat_id, user_id=user_id, text=str(parsed.get("text") or ""))
        return True

    return False
