from __future__ import annotations

import pytest

from core.cache import persist_cache
from core.db.pool_manager import remove_sync_pool
from tg_bot.storage import db


@pytest.mark.parametrize("cache_first", [False, True])
def test_storage_and_cache_keep_each_others_pool_usable(tmp_path, monkeypatch, cache_first: bool) -> None:
    db_path = str(tmp_path / "tg-shared.db")
    monkeypatch.setattr(db, "_db_path", lambda: db_path)
    monkeypatch.setattr(persist_cache, "_db_path", lambda: db_path)
    first_owner, second_owner = (persist_cache, db) if cache_first else (db, persist_cache)

    try:
        first = first_owner._get_pool()
        second = second_owner._get_pool()

        with first.connection() as conn:
            assert conn.execute("SELECT 1").fetchone()[0] == 1
        with second.connection() as conn:
            assert conn.execute("SELECT 2").fetchone()[0] == 2
        assert first is second
    finally:
        remove_sync_pool(db_path, close=True)
