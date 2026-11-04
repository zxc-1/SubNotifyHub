from __future__ import annotations

from typing import Any, Dict, Optional

from .backfill_flow import (
    run_backfill_next_page,
    run_include_current_once_after_subscribe,
    run_init_baseline_after_subscribe,
)


async def init_baseline_after_subscribe(*, chat_id: int, list_key: str) -> None:
    await run_init_baseline_after_subscribe(chat_id=chat_id, list_key=list_key)


async def include_current_once_after_subscribe(*, chat_id: int, list_key: str, limit: int = 10) -> Dict[str, Any]:
    return await run_include_current_once_after_subscribe(chat_id=chat_id, list_key=list_key, limit=limit)


async def backfill_next_page(*, chat_id: int, list_key: str, explicit_start: Optional[int] = None, count: Optional[int] = None) -> Dict[str, Any]:
    return await run_backfill_next_page(chat_id=chat_id, list_key=list_key, explicit_start=explicit_start, count=count)
