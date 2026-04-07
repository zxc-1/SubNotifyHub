from __future__ import annotations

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
