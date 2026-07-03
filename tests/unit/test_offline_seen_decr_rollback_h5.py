from __future__ import annotations

import os
from pathlib import Path

import pytest

from settings.runtime import reload_settings, set_settings
from tg_bot.storage import db as storage_db
from tg_bot.storage import schema
from tg_bot.storage.tables import offline as offline_tbl


@pytest.fixture
def isolated_tg_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "tg_bot_h5.db"
    os.environ["TG_BOT_DB_PATH"] = str(db_path)
    set_settings(None)
    reload_settings()
    storage_db.close_db()
    storage_db._DB_INITIALIZED = False
    storage_db._DB_INITIALIZED_FOR = ""
    schema.init_db()
    yield db_path
    storage_db.close_db()
    storage_db._DB_INITIALIZED = False
    storage_db._DB_INITIALIZED_FOR = ""
    os.environ.pop("TG_BOT_DB_PATH", None)
    set_settings(None)
    reload_settings()


def test_offline_seen_decr_rolls_back_a_premature_bump(isolated_tg_db: Path) -> None:
    """A failed submit must be retryable: decr undoes the bump so count goes back to 1."""
    key = "magnet:aaaabbbbccccddddeeeeffff0000111122223333"

    # First submit attempt: dedup bumps seen -> 1 (treated as "first, submit")
    assert offline_tbl.offline_seen_bump([key], now=1000.0) == [1]

    # Submit fails -> we must roll the count back so the next attempt is not skipped.
    offline_tbl.offline_seen_decr([key], now=1000.0)

    # Retry: dedup bumps again; because the failed bump was rolled back, this is
    # still "first submit" (count == 1), NOT the "skip" bucket (count == 2).
    assert offline_tbl.offline_seen_bump([key], now=2000.0) == [1]


def test_offline_seen_decr_never_goes_below_zero_and_removes_row(isolated_tg_db: Path) -> None:
    key = "magnet:0000111122223333444455556666777788889999"

    assert offline_tbl.offline_seen_bump([key], now=1000.0) == [1]
    # Decr twice: second decr must be a no-op (never negative), row removed at 0.
    offline_tbl.offline_seen_decr([key], now=1000.0)
    offline_tbl.offline_seen_decr([key], now=1000.0)

    # After rollback to 0, a fresh submit is still "first submit".
    assert offline_tbl.offline_seen_bump([key], now=3000.0) == [1]


def test_offline_seen_decr_only_affects_given_keys(isolated_tg_db: Path) -> None:
    ok_key = "magnet:1111111111111111111111111111111111111111"
    fail_key = "magnet:2222222222222222222222222222222222222222"

    # Both bumped to 1 during dedup pass.
    assert offline_tbl.offline_seen_bump([ok_key, fail_key], now=1000.0) == [1, 1]
    # Only the failed one is rolled back.
    offline_tbl.offline_seen_decr([fail_key], now=1000.0)

    # ok_key stays "seen once" -> next time it climbs to 2 (skip bucket).
    assert offline_tbl.offline_seen_bump([ok_key], now=2000.0) == [2]
    # fail_key was rolled back -> next time it is "first submit" again.
    assert offline_tbl.offline_seen_bump([fail_key], now=2000.0) == [1]


def test_rollback_failed_seen_counts_normalizes_magnet_urls(isolated_tg_db: Path) -> None:
    """The flow helper must key failed URLs the same way dedup did (magnet:<btih>)."""
    import asyncio

    from tg_bot.features.cloud115 import offline_dedup_flow

    btih = "abcdef0123456789abcdef0123456789abcdef01"
    key = f"magnet:{btih}"
    # A raw magnet URL with tracker params; dedup normalizes it to magnet:<btih>.
    failed_url = f"magnet:?xt=urn:btih:{btih}&dn=x&tr=udp://t.example:80"

    # Simulate the premature bump that dedup performed for this (later failed) submit.
    assert offline_tbl.offline_seen_bump([key], now=1000.0) == [1]

    asyncio.run(offline_dedup_flow.rollback_failed_seen_counts([failed_url]))

    # Rolled back -> a retry is still treated as first submit, not skipped.
    assert offline_tbl.offline_seen_bump([key], now=2000.0) == [1]


def test_rollback_failed_seen_counts_empty_is_noop(isolated_tg_db: Path) -> None:
    import asyncio

    from tg_bot.features.cloud115 import offline_dedup_flow

    # Must not raise on empty / blank input.
    asyncio.run(offline_dedup_flow.rollback_failed_seen_counts([]))
    asyncio.run(offline_dedup_flow.rollback_failed_seen_counts(["", "   "]))
