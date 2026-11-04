from __future__ import annotations

from typing import Any, Dict, Optional

from .backfill_flow import (
    rewind_backfill_after_resume,
    run_backfill_next_page,
    run_first_round_with_current,
    run_include_current_once_after_subscribe,
    run_init_baseline_after_subscribe,
    subscription_paused,
)


async def init_baseline_after_subscribe(*, chat_id: int, list_key: str) -> None:
    await run_init_baseline_after_subscribe(chat_id=chat_id, list_key=list_key)


async def include_current_once_after_subscribe(*, chat_id: int, list_key: str, limit: int = 10) -> Dict[str, Any]:
    return await run_include_current_once_after_subscribe(chat_id=chat_id, list_key=list_key, limit=limit)


async def backfill_next_page(*, chat_id: int, list_key: str, explicit_start: Optional[int] = None, count: Optional[int] = None) -> Dict[str, Any]:
    return await run_backfill_next_page(chat_id=chat_id, list_key=list_key, explicit_start=explicit_start, count=count)


async def first_round_with_current(*, chat_id: int, list_key: str, count: int = 10) -> Dict[str, Any]:
    return await run_first_round_with_current(chat_id=chat_id, list_key=list_key, count=count)


def is_subscription_paused(*, chat_id: int, list_key: str) -> bool:
    return subscription_paused(chat_id=chat_id, list_key=list_key)


def rewind_after_resume(*, chat_id: int, list_key: str) -> Dict[str, Any]:
    return rewind_backfill_after_resume(chat_id=chat_id, list_key=list_key)
