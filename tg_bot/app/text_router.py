from __future__ import annotations

from importlib import import_module
from typing import Any, Dict


def _text_handlers_module():
    return import_module("tg_bot.app.text_handlers")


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
    handlers = _text_handlers_module()

    if kind == "share_need_tmdb":
        await handlers.handle_share_need_tmdb(chat_id)
        return True

    if kind == "url_sets":
        await handlers.handle_url_sets(chat_id=chat_id, user_id=user_id, chat_type=chat_type, parsed=parsed)
        return True

    if kind == "share":
        await handlers.handle_share(chat_id=chat_id, user_id=user_id, chat_type=chat_type, parsed=parsed)
        return True

    if kind == "cloud115_offline":
        await handlers.handle_cloud115_offline(chat_id=chat_id, user_id=user_id, chat_type=chat_type, parsed=parsed)
        return True

    if kind == "cloud115_qrcode_login":
        await handlers.handle_cloud115_qrcode_login(chat_id=chat_id, user_id=user_id)
        return True

    # Plain text: keep silent by default, but allow opt-in behaviors
    # (e.g. pending share password reply).
    if kind == "text":
        await handlers.handle_plain_text(chat_id=chat_id, user_id=user_id, text=str(parsed.get("text") or ""))
        return True

    return False
