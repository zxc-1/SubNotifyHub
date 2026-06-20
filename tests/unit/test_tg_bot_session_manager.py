from __future__ import annotations

from typing import Any

import pytest

from tg_bot.common.session_manager import SessionManager


async def _answer_noop(*_args: Any, **_kwargs: Any) -> None:
    return None


async def _clear_noop(*_args: Any, **_kwargs: Any) -> None:
    return None


@pytest.mark.asyncio
async def test_require_callback_does_not_touch_sliding_ttl_before_owner_check(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    manager = SessionManager(cleanup_interval_sec=0)
    monkeypatch.setattr(manager, "_now", lambda: now)

    token = manager.create(
        "demo",
        chat_id=100,
        user_id=200,
        message_id=10,
        data={"offset": 0},
        ttl_sec=60,
        sliding=True,
    )
    exp_before = manager.get_item("demo", token, touch=False).exp_ts  # type: ignore[union-attr]

    now = 1010.0
    result = await manager.require_callback(
        "demo",
        token,
        chat_id=100,
        user_id=999,
        message_id=10,
        qid="qid-forbidden",
        answer_cb=_answer_noop,
        clear_keyboard=_clear_noop,
        touch=True,
    )

    exp_after = manager.get_item("demo", token, touch=False).exp_ts  # type: ignore[union-attr]
    assert result is None
    assert exp_after == exp_before


@pytest.mark.asyncio
async def test_require_callback_meta_mutation_persists_to_sqlite_across_reload(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import session_manager

    rows: dict[tuple[str, str], dict[str, Any]] = {}

    def _upsert_session(**kwargs: Any) -> None:
        rows[(str(kwargs["scope"]), str(kwargs["token"]))] = dict(kwargs, data=dict(kwargs.get("data") or {}))

    def _get_session(scope: str, token: str) -> dict[str, Any] | None:
        row = rows.get((scope, token))
        return dict(row, data=dict(row.get("data") or {})) if row else None

    manager = SessionManager(cleanup_interval_sec=0)
    monkeypatch.setattr(manager, "_use_sqlite", lambda: True)
    monkeypatch.setattr(session_manager.sessions_tbl, "upsert_session", _upsert_session)
    monkeypatch.setattr(session_manager.sessions_tbl, "get_session", _get_session)

    token = manager.create(
        "demo",
        chat_id=100,
        user_id=200,
        message_id=10,
        data={"offset": 0},
        ttl_sec=60,
        sliding=True,
    )
    meta = await manager.require_callback(
        "demo",
        token,
        chat_id=100,
        user_id=200,
        message_id=10,
        qid="qid-ok",
        answer_cb=_answer_noop,
        clear_keyboard=_clear_noop,
        touch=True,
    )

    assert meta is not None
    meta["offset"] = 7

    manager._items.clear()
    reloaded = manager.get_item("demo", token, touch=False)

    assert reloaded is not None
    assert reloaded.data["offset"] == 7
