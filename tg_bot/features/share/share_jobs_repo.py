from __future__ import annotations

"""Share job repository.

This thin wrapper isolates persistence of share↔TMDB mappings and pick jobs.
"""
from core.logging import get_biz_logger
biz = get_biz_logger(__name__)


import asyncio
from typing import Any, Dict, Optional

from tg_bot import storage


async def upsert_share_mapping(
    *,
    share_code: str,
    receive_code: str,
    tmdb_id: int,
    media_type: str,
    title: str = "",
    year: Optional[int] = None,
    season: Optional[int] = None,
    strength: str = "strong",
    confidence: float = 1.0,
    evidence_title: str = "",
    evidence_year: Optional[int] = None,
    file_sig: Optional[str] = None,
) -> None:
    await asyncio.to_thread(
        storage.upsert_mapping,
        share_code=str(share_code or ""),
        receive_code=str(receive_code or ""),
        tmdb_id=int(tmdb_id),
        media_type=str(media_type or "").strip().lower() or "movie",
        title=str(title or ""),
        year=year,
        season=season,
        strength=str(strength or "strong").strip().lower(),
        confidence=float(confidence or 0.0),
        evidence_title=str(evidence_title or ""),
        evidence_year=evidence_year,
        file_sig=(str(file_sig) if file_sig else None),
    )


async def get_share_mapping(share_code: str) -> Optional[Dict[str, Any]]:
    if not share_code:
        return None
    return await asyncio.to_thread(storage.get_mapping, str(share_code or ""))


def create_pick_job(*, chat_id: int, user_id: int, share_url: str, picks: list[dict], ttl: int = 1800) -> str:
    return storage.create_pending_choice(
        chat_id=int(chat_id),
        user_id=int(user_id),
        share_url=str(share_url or ""),
        picks=list(picks or []),
        ttl=int(ttl),
    )


async def cleanup_pick_jobs(ttl_sec: int = 1800) -> None:
    try:
        await asyncio.to_thread(storage.cleanup_pending, int(ttl_sec))
    except Exception:
        biz.detail("清理待选任务失败", exc_info=True)
        pass
