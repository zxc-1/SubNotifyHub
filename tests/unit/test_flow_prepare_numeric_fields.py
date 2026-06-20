from __future__ import annotations

import pytest

from application.usecases.share_resolver.flow_types import ResolveShareState


@pytest.mark.asyncio
async def test_load_cached_mapping_ignores_invalid_tmdb_id() -> None:
    from application.usecases.share_resolver import flow_prepare

    state = ResolveShareState(share_code="share-code")

    def _get_mapping_func(_share_code: str) -> dict[str, object]:
        return {
            "tmdb_id": "bad-tmdb-id",
            "strength": "strong",
            "receive_code": "cached-pass",
        }

    await flow_prepare._load_cached_mapping(state, get_mapping_func=_get_mapping_func)

    assert state.cached_strong is None
    assert state.cached_weak is None
