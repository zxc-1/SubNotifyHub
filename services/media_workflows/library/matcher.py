"""Evaluate catalog evidence and preserve competing identities for review."""

from collections import defaultdict
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from typing import Protocol

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import EpisodeKey, MediaEvidence, ParsedName, media_year_matches
from domain.media_workflows.season_mapping import mapped_episodes, mappings_for
from integrations.tmdb_match.query_variants import build_query_variants
from services.media_workflows.library.parser import normalized_title


class Catalog(Protocol):
    async def search(self, media_type: str, title: str, year: int | None) -> list[dict]: ...
    async def details(self, media_type: str, tmdb_id: int) -> dict: ...
    async def season(self, tmdb_id: int, season: int) -> dict: ...


@dataclass(frozen=True, slots=True)
class MatchResult:
    evidence: MediaEvidence
    decision: str
    canonical: dict | None = None
    candidates: tuple[dict, ...] = ()


def canonical_media(media_type: str, candidate: dict) -> dict:
    title = candidate.get("name" if media_type == "tv" else "title")
    date = candidate.get("first_air_date" if media_type == "tv" else "release_date")
    year = int(date[:4]) if isinstance(date, str) and len(date) >= 4 and date[:4].isdigit() else candidate.get("year")
    genres = [entry.get("id") for entry in candidate.get("genres") or [] if isinstance(entry, dict)]
    production = [entry.get("iso_3166_1") for entry in candidate.get("production_countries") or [] if isinstance(entry, dict)]
    identifier = candidate.get("id", candidate.get("tmdb_id"))
    if type(identifier) is not int or identifier < 1 or not isinstance(title, str) or not title:
        raise MediaWorkflowError("UPSTREAM_ERROR", "TMDB 条目缺少可确认的身份", retryable=True)
    origin = candidate.get("origin_country") or []
    keywords = candidate.get("keywords")
    keyword_entries = keywords.get("results" if media_type == "tv" else "keywords", []) if isinstance(keywords, dict) else []
    tmdb_keywords = [
        {"id": row["id"], "name": row["name"]}
        for row in keyword_entries or ()
        if isinstance(row, dict) and type(row.get("id")) is int and row["id"] > 0 and isinstance(row.get("name"), str) and row["name"]
    ]
    return {
        "media_type": media_type,
        "tmdb_id": identifier,
        "title": title,
        "original_title": candidate.get("original_name" if media_type == "tv" else "original_title"),
        "year": year if type(year) is int else None,
        "genre_ids": sorted({i for i in [*genres, *(candidate.get("genre_ids") or [])] if type(i) is int}),
        "countries": sorted({country for country in [*production, *origin] if isinstance(country, str)}),
        "production_countries": sorted({country for country in production if isinstance(country, str)}),
        "origin_countries": sorted({country for country in origin if isinstance(country, str)}),
        "tmdb_keywords": tmdb_keywords,
        "season_years": catalog_season_years(candidate) if media_type == "tv" else {},
        "original_language": candidate.get("original_language"),
    }


def _names(candidate: dict) -> list[tuple[str, str]]:
    names = [
        (candidate.get(key), "TMDB_TITLE" if key in {"title", "name"} else "TMDB_ORIGINAL_TITLE")
        for key in ("title", "name", "original_title", "original_name")
    ]
    aliases = list(candidate.get("aliases") or [])
    alternate = candidate.get("alternative_titles") or {}
    for row in alternate.get("titles", alternate.get("results", [])):
        if isinstance(row, dict):
            aliases.append(row.get("title"))
    translations = (candidate.get("translations") or {}).get("translations", [])
    for row in translations:
        if isinstance(row, dict) and isinstance(row.get("data"), dict):
            aliases.append(row["data"].get("title") or row["data"].get("name"))
    return [(name, reason) for name, reason in [*names, *((alias, "TMDB_ALIAS") for alias in aliases)] if isinstance(name, str) and name]


def catalog_titles(candidate: dict) -> tuple[str, ...]:
    return tuple(dict.fromkeys(name for name, _ in _names(candidate)))


def catalog_season_years(candidate: dict) -> dict[str, int]:
    return {
        str(row["season_number"]): int(date[:4])
        for row in candidate.get("seasons") or ()
        if isinstance(row, dict)
        and type(row.get("season_number")) is int
        and isinstance(date := row.get("air_date"), str)
        and len(date) >= 4
        and date[:4].isascii()
        and date[:4].isdigit()
    }


def _score(parsed: ParsedName, item: dict, media: dict, observations: tuple[tuple[int, int], ...]) -> tuple[float, tuple[str, ...]]:
    title = normalized_title(parsed.title)
    ranked = []
    for name, reason in _names(item):
        candidate = normalized_title(name)
        similarity = SequenceMatcher(None, title, candidate).ratio() if title and candidate else 0
        confidence = (0.94 if reason == "TMDB_TITLE" else 0.93) if similarity == 1 else similarity * 0.85
        ranked.append((confidence, reason))
    score, reason = max(ranked, default=(0.0, "TITLE_UNCONFIRMED"))
    reasons = [reason]
    if parsed.year is not None and media["year"] is not None:
        if media_year_matches(
            media["media_type"], parsed.year, media["year"], tuple(season for season, _ in parsed.season_episodes), catalog_season_years(item)
        ):
            score += 0.06
            reasons.append("TMDB_YEAR_MATCH")
        else:
            score = min(score - 0.10, 0.78)
            reasons.append("TMDB_YEAR_CONFLICT")
    observed = defaultdict(set)
    for season, episode in (*parsed.season_episodes, *observations):
        observed[season].add(episode)
    capacities = {row.get("season_number"): row.get("episode_count") for row in item.get("seasons") or [] if isinstance(row, dict)}
    known = [(episodes, capacities.get(season)) for season, episodes in observed.items() if type(capacities.get(season)) is int and capacities[season] > 0]
    if known:
        if any(len(episodes) > total or max(episodes) > total for episodes, total in known):
            reasons.append("SEASON_CAPACITY_CONFLICT")
            score = min(score, 0.79)
        elif all(len(episodes) == total for episodes, total in known):
            reasons.append("SEASON_CAPACITY_MATCH")
            score += 0.03
        else:
            reasons.extend(("SEASON_CAPACITY_COMPATIBLE", "SEASON_SAMPLE_PARTIAL"))
    return round(max(0.0, min(score, 1.0)), 4), tuple(reasons)


def _evidence(parsed: ParsedName, canonical: dict | None, score: float, reasons: tuple[str, ...], episodes=None) -> MediaEvidence:
    keys = ()
    if canonical is not None and canonical["media_type"] == "tv":
        keys = tuple(EpisodeKey("tv", canonical["tmdb_id"], season, episode) for season, episode in (parsed.season_episodes if episodes is None else episodes))
    return MediaEvidence(parsed.title, parsed.year, keys, parsed.quality, score, reasons)


def _mapped_parsed(parsed: ParsedName, media: dict, season_mappings) -> ParsedName:
    rules = mappings_for(season_mappings, media["media_type"], media["tmdb_id"])
    return replace(parsed, season_episodes=mapped_episodes(parsed.season_episodes, rules))


def _mapped_score(parsed, raw, canonical, observations, season_mappings, titles=()):
    mapped = _mapped_parsed(parsed, canonical, season_mappings)
    rules = mappings_for(season_mappings, canonical["media_type"], canonical["tmdb_id"])
    score, reasons = max(
        (_score(replace(mapped, title=title), raw, canonical, mapped_episodes(observations, rules)) for title in (parsed.title, *titles)),
        key=lambda row: row[0],
    )
    primary_score, _ = _score(mapped, raw, canonical, mapped_episodes(observations, rules))
    if titles and parsed.title and score > primary_score and primary_score < 0.9:
        score = min(score, 0.89)
        reasons += ("TITLE_EVIDENCE_CONFLICT",)
    if mapped.season_episodes != parsed.season_episodes:
        reasons += ("EPISODE_MAPPING_APPLIED",)
    return score, reasons


class MediaMatcher:
    def __init__(self, catalog: Catalog) -> None:
        self.catalog = catalog

    async def match(self, parsed: ParsedName, manual: dict | None = None) -> MediaEvidence:
        return (await self.resolve(parsed, manual=manual)).evidence

    async def resolve(
        self,
        parsed: ParsedName,
        *,
        manual: dict | None = None,
        confidence: float = 0.9,
        margin: float = 0.1,
        observations: tuple[tuple[int, int], ...] = (),
        unresolved_episode: bool = False,
        season_mappings=(),
        titles: tuple[str, ...] = (),
        media_type: str | None = None,
    ) -> MatchResult:
        if manual is not None:
            canonical = canonical_media(manual["media_type"], await self.catalog.details(manual["media_type"], manual["tmdb_id"]))
            episodes = tuple((row["season"], row["episode"]) for row in manual.get("episodes", []))
            return MatchResult(_evidence(parsed, canonical, 1.0, ("MANUAL_EVIDENCE",), episodes), "manual", canonical)
        if len(parsed.explicit_tmdb_ids) > 1:
            return MatchResult(_evidence(parsed, None, 0, ("TMDB_ID_CONFLICT",)), "review")
        if unresolved_episode:
            return MatchResult(_evidence(parsed, None, 0, ("EPISODE_MAPPING_REQUIRED",)), "review")
        if not parsed.title and not titles and parsed.explicit_tmdb_id is None:
            return MatchResult(_evidence(parsed, None, 0, ("TITLE_UNCONFIRMED",)), "review")
        media_types = ("tv",) if parsed.season_episodes else ("movie", "tv")
        if media_type in {"movie", "tv"}:
            if parsed.season_episodes and media_type != "tv":
                return MatchResult(_evidence(parsed, None, 0, ("MEDIA_TYPE_CONFLICT",)), "review")
            media_types = (media_type,)
        if parsed.explicit_tmdb_id is not None:
            return await self._explicit(parsed, media_types, season_mappings, observations)
        candidates, unavailable = await self._candidates(parsed, media_types, observations, season_mappings, titles)
        if not candidates or unavailable:
            reason = "TMDB_UNAVAILABLE" if unavailable else "TMDB_NO_MATCH"
            return MatchResult(_evidence(parsed, None, 0, (reason,)), "review", candidates=tuple(candidates))
        best = candidates[0]
        gap = best["confidence"] - candidates[1]["confidence"] if len(candidates) > 1 else 1.0
        chosen = best["confidence"] >= confidence and gap + 1e-9 >= margin
        if best["media_type"] == "tv" and not parsed.season_episodes:
            chosen = False
        if {"TMDB_YEAR_CONFLICT", "SEASON_CAPACITY_CONFLICT", "TITLE_EVIDENCE_CONFLICT"}.intersection(best["reasons"]):
            chosen = False
        reasons = (*best["reasons"], *(("TMDB_AMBIGUOUS",) if not chosen else ()))
        canonical = best["canonical"] if chosen else None
        episodes = _mapped_parsed(parsed, canonical, season_mappings).season_episodes if canonical else ()
        return MatchResult(_evidence(parsed, canonical, best["confidence"], reasons, episodes), "auto" if chosen else "review", canonical, tuple(candidates))

    async def _explicit(self, parsed: ParsedName, media_types: tuple[str, ...], season_mappings=(), observations=()) -> MatchResult:
        found = []
        unavailable = False
        for media_type in media_types:
            try:
                details = await self.catalog.details(media_type, parsed.explicit_tmdb_id)
                entry = canonical_media(media_type, details)
            except (MediaWorkflowError, TimeoutError) as exc:
                unavailable |= not isinstance(exc, MediaWorkflowError) or exc.code != "NOT_FOUND"
            else:
                found.append((entry, details))
        if len(found) == 1 and (not unavailable or len(media_types) == 1):
            canonical, details = found[0]
            mapped = _mapped_parsed(parsed, canonical, season_mappings)
            if not media_year_matches(
                canonical["media_type"], parsed.year, canonical["year"], tuple(season for season, _ in mapped.season_episodes), catalog_season_years(details)
            ):
                return MatchResult(_evidence(parsed, None, 0, ("TMDB_YEAR_CONFLICT",)), "review", candidates=(canonical,))
            _, reasons = _mapped_score(parsed, details, canonical, observations, season_mappings)
            if "SEASON_CAPACITY_CONFLICT" in reasons:
                return MatchResult(_evidence(parsed, None, 0, ("SEASON_CAPACITY_CONFLICT",)), "review", candidates=(canonical,))
            if canonical["media_type"] != "tv" or parsed.season_episodes:
                reasons = ("TMDB_EXPLICIT_ID",) + (("EPISODE_MAPPING_APPLIED",) if mapped.season_episodes != parsed.season_episodes else ())
                return MatchResult(_evidence(parsed, canonical, 1.0, reasons, mapped.season_episodes), "auto", canonical)
        reason = "TMDB_UNAVAILABLE" if unavailable else "TMDB_EXPLICIT_ID_UNRESOLVED"
        return MatchResult(_evidence(parsed, None, 0, (reason,)), "review", candidates=tuple(entry for entry, _ in found))

    async def _candidates(
        self, parsed: ParsedName, media_types: tuple[str, ...], observations: tuple[tuple[int, int], ...], season_mappings=(), titles=()
    ) -> tuple[list[dict], bool]:
        found = {}
        unavailable = False
        evidence_titles = tuple(dict.fromkeys(title for title in (parsed.title, *titles) if title))
        # Full evidence titles get a query slot before shortened recall variants.
        queries = tuple(dict.fromkeys((*evidence_titles, *(variant for title in evidence_titles for variant in build_query_variants(title)))))[:6]
        for media_type in media_types:
            for title in queries:
                try:
                    rows = await self.catalog.search(media_type, title, parsed.year)
                    if not rows and parsed.year is not None:
                        rows = await self.catalog.search(media_type, title, None)
                except (MediaWorkflowError, TimeoutError):
                    unavailable = True
                    continue
                for raw in rows[:10]:
                    try:
                        canonical = canonical_media(media_type, raw)
                    except MediaWorkflowError:
                        continue
                    key = media_type, canonical["tmdb_id"]
                    found[key] = (raw, canonical, _mapped_score(parsed, raw, canonical, observations, season_mappings, titles))
        ranked = sorted(found.items(), key=lambda item: (-item[1][2][0], item[0]))
        output = []
        for key, (raw, canonical, _) in ranked[:5]:
            try:
                details = await self.catalog.details(*key)
                raw = {**raw, **details}
                canonical = canonical_media(key[0], raw)
            except (MediaWorkflowError, TimeoutError):
                unavailable = True
            score, reasons = _mapped_score(parsed, raw, canonical, observations, season_mappings, titles)
            output.append({**canonical, "canonical": canonical, "confidence": score, "reasons": reasons})
        return sorted(output, key=lambda row: (-row["confidence"], row["media_type"], row["tmdb_id"])), unavailable
