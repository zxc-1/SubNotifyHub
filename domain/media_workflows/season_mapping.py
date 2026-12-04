"""Translate resource coordinates once, keeping catalog coordinates stable."""

from collections.abc import Mapping, Sequence


def mapped_episodes(episodes: Sequence[tuple[int, int]], mappings: Sequence[Mapping]) -> tuple[tuple[int, int], ...]:
    result = []
    for season, episode in episodes:
        selected = next(
            (row for row in mappings if season == row["resource_season"] and row["resource_episodes_range"][0] <= episode <= row["resource_episodes_range"][1]),
            None,
        )
        if selected:
            start = selected["resource_episodes_range"][0]
            result.append((selected["tmdb_season"], selected["tmdb_episodes_range"][0] + episode - start))
        else:
            result.append((season, episode))
    return tuple(sorted(set(result)))


def mappings_for(entries: Sequence[Mapping], media_type: str, tmdb_id: int) -> tuple[dict, ...]:
    if media_type != "tv":
        return ()
    selected = next((entry for entry in entries if entry["tmdb_id"] == tmdb_id and entry.get("enabled", True)), None)
    return tuple(selected["mappings"]) if selected else ()
