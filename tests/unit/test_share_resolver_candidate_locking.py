from __future__ import annotations

from typing import Any

from application.usecases.share_resolver.candidate_locking import external_lock_branch, locked_branch_payload
from application.usecases.share_resolver.flow_types import ResolveShareState


class _Biz:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def warn(self, message: str, **kwargs: Any) -> None:
        self.events.append((message, kwargs))

    def ok(self, message: str, **kwargs: Any) -> None:
        self.events.append((message, kwargs))

    def step(self, message: str, **kwargs: Any) -> None:
        self.events.append((message, kwargs))


class _Logger:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def warn_once(self, message: str, **kwargs: Any) -> None:
        self.events.append({"message": message, "kwargs": kwargs})


def test_external_lock_branch_rejects_non_numeric_candidate_tmdb_id_without_raising() -> None:
    logger = _Logger()
    state = ResolveShareState(
        cands_all=[{"tmdb_id": "not-a-number", "media_type": "movie", "title": "坏候选"}],
        used_mt="movie",
    )

    result = external_lock_branch(
        state,
        {
            "locked": True,
            "locked_tmdb_id": 558582,
            "lock_provider": "imdb",
            "lock_stage": "stage_a",
        },
        biz=_Biz(),
        logger=logger,
    )

    assert result is None
    assert logger.events


def test_locked_branch_payload_normalizes_bad_used_season() -> None:
    state = ResolveShareState(
        q_title="Dune",
        used_mt="tv",
        cands_all=[{"tmdb_id": 77, "media_type": "tv"}],
        cands_show=[{"tmdb_id": 77, "media_type": "tv"}],
    )
    state.used_season = "bad-season"  # type: ignore[assignment]

    result = locked_branch_payload(
        state,
        {"tmdb_id": 77, "media_type": "tv", "title": "Dune"},
        77,
    )

    assert result["used_season"] is None
    assert result["used_title"] == "Dune"


def test_external_lock_branch_normalizes_bad_evidence_level() -> None:
    state = ResolveShareState(
        cands_all=[{"tmdb_id": 77, "media_type": "tv", "title": "Dune"}],
        used_mt="tv",
    )
    state.evidence_level = "bad-level"  # type: ignore[assignment]
    biz = _Biz()

    result = external_lock_branch(
        state,
        {
            "locked": True,
            "locked_tmdb_id": 77,
            "lock_provider": "imdb",
            "lock_stage": "stage_a",
        },
        biz=biz,
        logger=_Logger(),
    )

    assert result is not None
    assert biz.events[-1][1]["evidence_level"] == 0
