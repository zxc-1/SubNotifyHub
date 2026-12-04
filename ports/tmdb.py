"""TMDB port definitions (P1).

Feature layers should depend on this protocol rather than hard-coding TMDB HTTP calls.
Concrete adapters live in :mod:`integrations`.
"""

from __future__ import annotations

from typing import Any, Mapping, Protocol, runtime_checkable


@runtime_checkable
class TmdbGateway(Protocol):
    """A semantic TMDB gateway.

    The application layer should call these high-level methods (search/detail/find)
    instead of constructing raw REST paths. Concrete implementations live in
    :mod:`integrations`.

    Notes:
    - ``media_type`` should be "movie" or "tv".
    - Methods return parsed JSON dicts on success, otherwise ``None``.
    """

    async def search(
        self,
        media_type: str,
        *,
        query: str,
        year: int | None = None,
        first_air_date_year: int | None = None,
        page: int | None = None,
        include_adult: bool | None = None,
    ) -> dict[str, Any] | None: ...

    async def fetch_detail(
        self,
        media_type: str,
        tmdb_id: int | str,
        *,
        append_to_response: str | None = None,
    ) -> dict[str, Any] | None: ...

    async def find_by_external_id(
        self,
        external_id: str,
        *,
        external_source: str = "imdb_id",
    ) -> dict[str, Any] | None: ...

    async def alias_titles(self, media_type: str, tmdb_id: int | str) -> dict[str, Any] | None: ...

    # Backward-compatible escape hatch.
    # Prefer the semantic methods above in new code.
    async def get_json(self, path: str, *, params: Mapping[str, Any] | None = None) -> dict[str, Any] | None: ...

    async def configuration_list(self, name: str) -> list[dict[str, Any]] | None:
        """Read the fixed languages or countries configuration list."""
        ...
