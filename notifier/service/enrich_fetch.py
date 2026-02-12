from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

from notifier.metadata.mediainfo import load_mediainfo_with_wait
from notifier.metadata.tmdb_client import fetch_tmdb_for
from notifier.models import EmbyItem, LocalMeta, MediaInfo, TmdbMeta


async def load_mediainfo(path: str) -> Optional[MediaInfo]:
    """Thin wrapper for MediaInfo loading.

    Kept in a separate module so it can be mocked in tests.
    """
    if not path:
        return None
    return await asyncio.to_thread(load_mediainfo_with_wait, Path(path))


async def fetch_tmdb(item: EmbyItem, local_meta: LocalMeta) -> Optional[TmdbMeta]:
    """Thin wrapper for TMDB fetch.

    Kept in a separate module so it can be mocked in tests.
    """
    return await fetch_tmdb_for(item, local_meta)
