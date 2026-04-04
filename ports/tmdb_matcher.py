"""TMDB matcher port definitions (P1).

The share resolver use-case historically imported :mod:`integrations.tmdb_match`
directly. To keep the application layer independent from concrete integrations,
we expose the required surface as a port (protocol) and inject an adapter via
AppContext (bootstrap wiring).

Note: this protocol intentionally mirrors the *current* public surface used by
share_resolver. Pure logic can be moved into domain/application later without
changing call sites (the adapter can delegate).
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Pattern, Protocol, Sequence, runtime_checkable


@runtime_checkable
class CandidateLike(Protocol):
    tmdb_id: int
    media_type: str  # movie/tv
    title: str
    year: Optional[int]
    rating: Optional[float]
    vote_count: Optional[int]
    score: Optional[float]
    extra: Optional[Dict[str, Any]]


@runtime_checkable
class TmdbMatcher(Protocol):
    # Patterns
    IMDB_ID_RE: Pattern[str]

    # Pure-ish helpers
    def normalize_title(self, title: str) -> str: ...
    def parse_title_year_from_filename(self, name: str) -> tuple[str, Optional[int], Optional[int]]: ...
    def detect_tv_hint(self, name: str) -> Optional[int]: ...
    def extract_imdb_id_from_text(self, text: str) -> Optional[str]: ...
    def extract_tmdb_id_from_text(self, text: str) -> Optional[int]: ...
    def make_title_fingerprint(self, title: str, year: Optional[int], media_type: str, season: Optional[int]) -> str: ...
    def make_series_fingerprints(self, title: str, year: Optional[int] = None) -> Sequence[str]: ...
    def score_candidate(self, query_title: str, query_year: Optional[int], cand: CandidateLike) -> float: ...
    def score_candidate_meta(
        self,
        query_title: str,
        query_year: Optional[int],
        cand: CandidateLike,
        *,
        idf: Optional[Dict[str, float]] = None,
    ) -> tuple[float, float, str]: ...

    def should_auto_pick(self, scores: list[tuple[CandidateLike, float]], *, ctx: Optional[Dict[str, Any]] = None) -> bool: ...

    # I/O helpers
    async def fetch_tmdb_detail(
        self,
        tmdb_id: int,
        *,
        prefer_media_type: Optional[str] = None,
        language: Optional[str] = None,
        region: Optional[str] = None,
    ) -> dict[str, Any] | None: ...

    async def fetch_tv_season_episode_count(
        self,
        tv_id: int,
        season_number: int,
        *,
        language: Optional[str] = None,
        region: Optional[str] = None,
    ) -> Optional[int]: ...

    async def find_by_external_id(self, external_id: str, *, external_source: str = "imdb_id") -> list[CandidateLike]: ...
    async def alias_titles(self, tmdb_id: int, *, media_type: str, lang: str = "en-US") -> list[str]: ...

    async def guess_tmdb_from_filename(
        self,
        name: str,
        *,
        force_media_type: Optional[str] = None,
        mode: str = "full",
    ) -> Dict[str, Any]: ...
