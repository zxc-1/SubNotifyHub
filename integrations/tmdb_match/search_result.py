"""Search outcomes distinguish a verified empty response from a failed recall."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from domain.tmdb_match.types import Candidate


class TmdbSearchError(RuntimeError):
    def __init__(self, reason: str, status: int | None = None) -> None:
        self.reason = reason
        self.status = status
        super().__init__(reason if status is None else f"{reason} (HTTP {status})")


class SearchCandidates(list[Candidate]):
    def __init__(self, candidates: Iterable[Candidate] = (), *, complete: bool = True, errors: tuple[str, ...] = ()) -> None:
        super().__init__(candidates)
        self.complete = complete
        self.errors = tuple(errors)


def is_valid_search_response(status: int, data: Any) -> bool:
    return status == 200 and isinstance(data, dict) and isinstance(data.get("results"), list)
