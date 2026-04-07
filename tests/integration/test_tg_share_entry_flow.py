from __future__ import annotations

from types import SimpleNamespace

import pytest

import tg_bot.app.handlers_share as handlers_share
from tg_bot.features.share import callbacks, resolve_no_tmdb


class _GuardContext:
    async def __aenter__(self) -> bool:
        return True

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


@pytest.mark.asyncio
async def test_share_entry_flow_matches_workflow_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    trace = callbacks.build_share_entry_trace(tmdb_id=None)
    observed_steps = ["route"]
    emitted: list[str] = []

    async def _fake_prepare_processing_message(chat_id: int, edit_message_id: int | None) -> int:
        observed_steps.append("submit")
        assert chat_id == 1001
        assert edit_message_id is None
        return 501

    async def _fake_run_share_resolution(**kwargs):
        assert kwargs["share_url"] == "https://115.com/s/demo"
        return {"ok": False, "reason": "no_tmdb_api_key"}

    async def _fake_emit_share_message(*, chat_id: int, processing_id: int | None, msg, reply_markup=None, final: bool = False) -> None:
        observed_steps.append("fallback")
        assert chat_id == 1001
        assert processing_id == 501
        emitted.append(str(msg))

    monkeypatch.setattr(resolve_no_tmdb, "SINGLEFLIGHT", SimpleNamespace(guard=lambda *_args, **_kwargs: _GuardContext()))
    monkeypatch.setattr(resolve_no_tmdb, "_prepare_processing_message", _fake_prepare_processing_message)
    monkeypatch.setattr(resolve_no_tmdb, "_run_share_resolution", _fake_run_share_resolution)
    monkeypatch.setattr(resolve_no_tmdb, "_emit_share_message", _fake_emit_share_message)

    await handlers_share.run_share_urls(
        chat_id=1001,
        user_id=2002,
        share_urls=["https://115.com/s/demo"],
        tmdb_id=None,
        season=None,
        hint_text="Dune",
        hint_text_raw="Dune",
    )

    assert observed_steps == trace["steps"]
    assert len(emitted) == 1
    assert "TMDB_API_KEY" in emitted[0]
