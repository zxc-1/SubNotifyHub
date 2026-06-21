from __future__ import annotations

from typing import Any

import pytest

from application.usecases.share_resolver.flow_types import ResolveShareCommand, ResolveShareState


class _Biz:
    def step(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def ok(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def info(self, *_args: Any, **_kwargs: Any) -> None:
        return None


@pytest.mark.asyncio
async def test_finalize_share_resolution_normalizes_bad_state_numeric_fields() -> None:
    from application.usecases.share_resolver import flow_finalize

    state = ResolveShareState(q_title="Dune", used_title="Dune", used_mt="movie")
    state.q_year = "bad-q-year"  # type: ignore[assignment]
    state.evidence_level = "bad-level"  # type: ignore[assignment]
    captured: dict[str, Any] = {}

    async def _finalize_func(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"ok": True, "tmdb_id": 1, "media_type": "movie"}

    result = await flow_finalize.finalize_share_resolution(
        ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo"),
        state,
        branch_result={
            "kind": "persist",
            "used_title": "Dune",
            "used_mt": "movie",
            "ok_pick": True,
            "decision": "auto_bind",
        },
        finalize_func=_finalize_func,
        upsert_mapping_func=lambda **_kwargs: None,
        biz=_Biz(),
    )

    assert result["ok"] is True
    assert captured["q_year"] is None
    assert captured["evidence_level"] == 0
