from __future__ import annotations

"""Small helpers to add structured-ish context to logs."""

from typing import Any, Dict, Optional


def build_log_prefix(*, update_id: str | None, chat_id: int | None, user_id: int | None) -> str:
    u = update_id or '-'
    c = str(chat_id) if chat_id is not None else '-'
    uid = str(user_id) if user_id is not None else '-'
    return f"[tg u={u} c={c} uid={uid}]"


def build_log_extra(*, update_id: str | None, chat_id: int | None, user_id: int | None) -> Dict[str, Any]:
    return {
        "tg_update_id": update_id,
        "tg_chat_id": chat_id,
        "tg_user_id": user_id,
    }
