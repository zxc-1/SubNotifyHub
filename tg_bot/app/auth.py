from __future__ import annotations

import re
from typing import Any

from core.logging import get_biz_logger
from ports.settings_provider import get_settings

biz = get_biz_logger(__name__)


def _normalize_allowed_chat_ids(val: Any) -> set[int]:
    """Normalize TG_BOT_ALLOWED_CHAT_IDS into a set[int].

    Accepts the same forms as _normalize_allowed_user_ids.
    """
    return _normalize_allowed_user_ids(val)


def _normalize_allowed_user_ids(val: Any) -> set[int]:
    """Normalize TG_BOT_ALLOWED_USER_IDS into a set[int].

    Accepts:
    - list/tuple/set of ints/strings
    - a comma/space separated string like "123,456"
    """
    if val is None:
        return set()
    items: list[Any]
    if isinstance(val, (list, tuple, set)):
        items = list(val)
    elif isinstance(val, str):
        s = val.strip()
        if not s:
            return set()
        items = [x for x in re.split(r"[\s,;]+", s) if x]
    else:
        items = [val]
    out: set[int] = set()
    for x in items:
        try:
            xi = int(str(x).strip())
            if xi > 0:
                out.add(xi)
        except Exception:
            biz.detail(
                "ℹ️ [用户ID解析]失败：无法将配置值转换为有效的用户 ID。"
                "可能原因：配置值不是数字、包含非法字符、格式错误。"
                "影响：该用户 ID 将被忽略，对应用户可能无法使用机器人",
                原始值=str(x),
                exc_info=True,
            )
            continue
    return out


def _is_authorized(*, user_id: int, chat_type: str, chat_id: int) -> tuple[bool, set[int]]:
    """Auth gate for TG callbacks.

    - Inbound messages are still limited to private chat (see dispatcher message path).
    - Callbacks must work in the notification channel/group as well (e.g. 展开榜单).

    Rules:
      1) TG_BOT_INBOUND_ENABLED must be true
      2) user_id must be in TG_BOT_ALLOWED_USER_IDS
      3) For non-private chats, enforce chat_id allowlist only if TG_BOT_ALLOWED_CHAT_IDS is configured.
    """
    s = get_settings()
    if not bool(getattr(s, "TG_BOT_INBOUND_ENABLED", False)):
        return (False, set())

    allowed_ids = _normalize_allowed_user_ids(getattr(s, "TG_BOT_ALLOWED_USER_IDS", None))
    if (not allowed_ids) or (int(user_id) not in allowed_ids):
        return (False, allowed_ids)

    ct = str(chat_type or "").strip().lower()
    if ct and ct != "private":
        # Callbacks (inline buttons) can appear in forwarded messages or in other chats
        # where the bot has already sent a message. We keep the strong *user_id* allowlist
        # and (for most callbacks) we also validate the embedded payload chat_id in the
        # handler itself. So we only enforce a chat_id allowlist when the operator
        # explicitly sets TG_BOT_ALLOWED_CHAT_IDS.
        allowed_chats = _normalize_allowed_chat_ids(getattr(s, "TG_BOT_ALLOWED_CHAT_IDS", None))
        if allowed_chats and int(chat_id or 0) not in allowed_chats:
            return (False, allowed_ids)

    return (True, allowed_ids)


normalize_allowed_user_ids = _normalize_allowed_user_ids
is_authorized = _is_authorized


__all__ = [
    "is_authorized",
    "normalize_allowed_user_ids",
    "_is_authorized",
    "_normalize_allowed_user_ids",
]
