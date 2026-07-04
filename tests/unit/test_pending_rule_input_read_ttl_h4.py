from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from settings.runtime import reload_settings, set_settings
from tg_bot.storage import db as storage_db
from tg_bot.storage import schema
from tg_bot.storage.tables import pending_rule_input as pri


@pytest.fixture
def isolated_tg_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "tg_bot_h4.db"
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


def _upsert(chat_id: int, user_id: int) -> None:
    pri.upsert_pending_rule_input(
        chat_id=chat_id,
        user_id=user_id,
        owner_chat_id=chat_id,
        list_key="lk",
        list_url="url:lk",
        chat_type="private",
        message_id=1,
        panel_token="tok",
        field="kw_white",
    )


def test_fresh_pending_is_returned(isolated_tg_db: Path) -> None:
    _upsert(100, 7)
    got = pri.get_pending_rule_input(chat_id=100, user_id=7)
    assert got is not None
    assert got["list_key"] == "lk"


def test_expired_pending_is_treated_as_missing_and_deleted(isolated_tg_db: Path) -> None:
    """H4: 读取期即校验 TTL，过期记录视为不存在，且顺手删除（不依赖后台清理任务）。"""
    _upsert(100, 7)

    # Force the row to look old by rewriting created_at far in the past.
    import sqlite3

    with sqlite3.connect(isolated_tg_db) as conn:
        conn.execute(
            "UPDATE pending_rule_input SET created_at=? WHERE chat_id=? AND user_id=?",
            (int(time.time()) - 3600, 100, 7),
        )
        conn.commit()

    # Default max_age is 1800s -> a 1-hour-old record must be treated as missing.
    got = pri.get_pending_rule_input(chat_id=100, user_id=7)
    assert got is None

    # And it must have been deleted (so it can't ever swallow a later message).
    with sqlite3.connect(isolated_tg_db) as conn:
        remaining = conn.execute(
            "SELECT COUNT(*) FROM pending_rule_input WHERE chat_id=? AND user_id=?",
            (100, 7),
        ).fetchone()[0]
    assert remaining == 0


def test_custom_max_age_seconds_boundary(isolated_tg_db: Path) -> None:
    _upsert(100, 7)
    import sqlite3

    with sqlite3.connect(isolated_tg_db) as conn:
        conn.execute(
            "UPDATE pending_rule_input SET created_at=? WHERE chat_id=? AND user_id=?",
            (int(time.time()) - 100, 100, 7),
        )
        conn.commit()

    # With a generous window, the 100s-old record is still valid.
    assert pri.get_pending_rule_input(chat_id=100, user_id=7, max_age_seconds=1000) is not None
    # With a tight window, it is expired.
    assert pri.get_pending_rule_input(chat_id=100, user_id=7, max_age_seconds=50) is None
