"""Compile bounded, ordered media search keywords."""

import re
import unicodedata
from collections.abc import Iterator

from domain.media_workflows.search import SearchQuery

_GENERIC_SEASON = re.compile(r"^(?:s(?:eason)?\s*\d+|第?\s*[0-9一二三四五六七八九十零]+\s*季|specials?)$", re.IGNORECASE)


def _keyword(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())[:100]


def _season_keywords(query: SearchQuery) -> Iterator[str]:
    titles = tuple(_keyword(title).casefold() for title in (query.title, query.original_title, *query.aliases) if title)
    for name in query.season_names:
        value = _keyword(name)
        if value.isdecimal() or _GENERIC_SEASON.fullmatch(value):
            continue
        folded = value.casefold()
        if any(folded.startswith(title) and _GENERIC_SEASON.fullmatch(folded[len(title) :].lstrip(" :·–—-")) for title in titles):
            continue
        yield name


class QueryPlanner:
    @staticmethod
    def build(query: SearchQuery, max_keywords: int, *, legacy_season_keywords: bool = False) -> tuple[str, ...]:
        if max_keywords <= 0:
            return ()
        titles = tuple(title for title in (query.title, query.original_title) if title)
        extra = []
        if query.media_type == "movie" and query.year is not None:
            extra.extend(f"{title} {query.year}" for title in titles)
        for title in titles:
            simplified = re.sub(r"\([^)]*\)", "", unicodedata.normalize("NFKC", title))
            simplified = re.sub(r"\b\d{4}\b", "", simplified)
            extra.append(simplified)
        original = query.original_title or ""
        if len(re.findall(r"[a-zA-Z]", original)) > len(re.sub(r"\s", "", original)) * 0.7:
            for suffix in (" Later", " Returns", " Part", " II", " 2"):
                if original.endswith(suffix):
                    shortened = original[: -len(suffix)].strip()
                    if len(shortened) > 2:
                        extra.append(shortened)
                    break
        unique = {}
        if legacy_season_keywords:
            season_keywords = query.season_names
        else:
            season_keywords = tuple(_season_keywords(query)) if query.media_type == "tv" else ()
        for text in (*query.custom_keywords, *titles, *extra, *season_keywords):
            value = _keyword(text)
            if value and not _GENERIC_SEASON.fullmatch(value):
                unique.setdefault(value.casefold(), value)
            if len(unique) >= max_keywords:
                break
        return tuple(unique.values())
