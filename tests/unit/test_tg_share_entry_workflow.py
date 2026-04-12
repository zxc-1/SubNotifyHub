from __future__ import annotations

import importlib

import pytest

from tg_bot.app import router
from tg_bot.features.share import resolve_no_tmdb


def test_share_entry_route_trace_matches_submit_workflow() -> None:
    trace = router.build_share_route_trace(tmdb_id=None)

    assert trace == {
        "route": "share_entry",
        "submit_owner": "share_submit_workflow",
        "fallback_reply_code": "share_no_tmdb_fallback",
        "steps": ["route", "submit", "fallback"],
    }


def test_share_entry_preserves_no_tmdb_fallback_reply_code() -> None:
    payload = resolve_no_tmdb.build_share_no_tmdb_fallback_payload("no_tmdb_api_key", {})

    assert payload["reply_code"] == "share_no_tmdb_fallback"
    assert "TMDB_API_KEY" in payload["message"]


@pytest.mark.asyncio
async def test_resolve_no_tmdb_public_entry_preserves_share_submit_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    workflow_module = importlib.import_module("tg_bot.features.share.share_submit_workflow")
    observed: dict[str, object] = {}

    async def _fake_handle_submit(self, ctx) -> None:  # type: ignore[no-untyped-def]
        observed.update(
            {
                "chat_id": ctx.chat_id,
                "user_id": ctx.user_id,
                "share_url": ctx.share_url,
                "hint_text": ctx.hint_text,
                "hint_text_raw": ctx.hint_text_raw,
                "season_hint": ctx.season_hint,
                "edit_message_id": ctx.edit_message_id,
            }
        )

    monkeypatch.setattr(workflow_module.ShareSubmitWorkflow, "handle_submit", _fake_handle_submit)

    await resolve_no_tmdb.handle_share_without_tmdb(
        chat_id=1001,
        user_id=2002,
        share_url="https://115.com/s/demo",
        hint_text="Dune",
        hint_text_raw="https://115.com/s/demo\nDune",
        season_hint=1,
        edit_message_id=501,
    )

    assert observed == {
        "chat_id": 1001,
        "user_id": 2002,
        "share_url": "https://115.com/s/demo",
        "hint_text": "Dune",
        "hint_text_raw": "https://115.com/s/demo\nDune",
        "season_hint": 1,
        "edit_message_id": 501,
    }
