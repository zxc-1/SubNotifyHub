from __future__ import annotations

import re
from typing import Any

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger
from ports.settings_provider import get_settings

biz = get_biz_logger(__name__)


def _normalize_allowed_chat_ids(val: Any) -> set[int]:
    """Normalize TG_BOT_ALLOWED_CHAT_IDS into a set[int].

    Telegram group/channel chat IDs can be negative; only zero is invalid.
    """
    return _normalize_allowed_ids(val, allow_negative=True, label="聊天 ID")


def _normalize_allowed_user_ids(val: Any) -> set[int]:
    """Normalize TG_BOT_ALLOWED_USER_IDS into a set[int].

    Accepts:
    - list/tuple/set of ints/strings
    - a comma/space separated string like "123,456"
    """
    return _normalize_allowed_ids(val, allow_negative=False, label="用户 ID")


def _chat_allowlist_configured(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, tuple, set)):
        return any(str(x).strip() for x in val if x is not None)
    return True


def _normalize_allowed_ids(val: Any, *, allow_negative: bool, label: str) -> set[int]:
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
            if xi > 0 or (allow_negative and xi < 0):
                out.add(xi)
        except Exception:
            biz.detail(
                f"ℹ️ [{label}解析]失败：无法将配置值转换为有效的{label}。"
                "可能原因：配置值不是数字、包含非法字符、格式错误。"
                f"影响：该{label}将被忽略，对应对象可能无法使用机器人",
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

    IMPORTANT (owner recheck — M1):
      This gate ONLY proves "the actor is an allowed user". It does NOT prove the
      actor is the owner of the specific message/session the button belongs to.
      By default (no TG_BOT_ALLOWED_CHAT_IDS) any allowed user sharing a group can
      click another user's inline buttons. Therefore EVERY write-capable callback
      handler (cancel / submit / deliver / run / unlock / commit …) MUST re-check the
      payload/session owner (chat_id AND user_id) before mutating state, and MUST be
      idempotent (CALLBACK_GUARD). A new write handler that skips owner recheck is a
      security bug, not a style nit. Read-only navigation (paging/menus) is exempt.
    """
    s = get_settings()
    if not parse_bool_flag(getattr(s, "TG_BOT_INBOUND_ENABLED", False), default=False):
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
        raw_allowed_chats = getattr(s, "TG_BOT_ALLOWED_CHAT_IDS", None)
        allowed_chats = _normalize_allowed_chat_ids(raw_allowed_chats)
        if _chat_allowlist_configured(raw_allowed_chats) and int(chat_id or 0) not in allowed_chats:
            return (False, allowed_ids)

    return (True, allowed_ids)


normalize_allowed_user_ids = _normalize_allowed_user_ids
is_authorized = _is_authorized


__all__ = [
    "is_authorized",
    "normalize_allowed_user_ids",
    "_is_authorized",
    "_normalize_allowed_chat_ids",
    "_normalize_allowed_user_ids",
]
