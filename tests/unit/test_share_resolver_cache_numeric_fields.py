from __future__ import annotations


def test_resolve_from_caches_initial_ignores_invalid_tmdb_id() -> None:
    from application.usecases.share_resolver import cache

    decision_trace: list[str] = []

    result = cache.resolve_from_caches_initial(
        cached_strong={
            "tmdb_id": "bad-tmdb-id",
            "media_type": "movie",
            "title": "Dune",
        },
        share_code="share-code",
        receive_code="receive-code",
        decision_trace=decision_trace,
    )

    assert result is None
    assert decision_trace == []
