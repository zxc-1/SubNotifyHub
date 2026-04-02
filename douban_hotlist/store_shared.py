from __future__ import annotations

import time

from core.logging import get_biz_logger
from tg_bot.storage import db as _db
from tg_bot.storage.schema import init_db

biz = get_biz_logger("douban_hotlist.store")
__all__ = ["_db", "_now", "biz", "init_db"]


def _now() -> float:
    return float(time.time())
