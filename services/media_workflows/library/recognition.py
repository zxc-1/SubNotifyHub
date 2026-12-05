"""Combine complete share evidence without merging unrelated works or trusting search order."""

import re
from collections import defaultdict
from dataclasses import asdict, replace
from pathlib import PurePosixPath

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.library.matcher import MediaMatcher
from services.media_workflows.library.parser import has_unmapped_episode, normalized_title, parse_media_name
from services.media_workflows.library.share_analysis_views import media_hint


def recognition_hints(*, tmdb_id=None, season=None, media_type=None, hint_text=None):
    for key, value, minimum in (("tmdb_id", tmdb_id, 1), ("season", season, 0)):
        if value is not None and (type(value) is not int or value < minimum):
            raise MediaWorkflowError("VALIDATION_ERROR", f"识别提示 {key} 不合法")
    if media_type not in {None, "", "movie", "tv"}:
        raise MediaWorkflowError("VALIDATION_ERROR", "识别提示媒体类型不合法")
    if hint_text is not None and (not isinstance(hint_text, str) or len(hint_text) > 4096):
        raise MediaWorkflowError("VALIDATION_ERROR", "识别提示文本不合法")
    text = hint_text or ""
    link = re.search(r"https?://(?:www\.)?themoviedb\.org/(movie|tv)/(\d+)", text)
    if link:
        if tmdb_id is not None and tmdb_id != int(link[2]) or media_type and media_type != link[1]:
            raise MediaWorkflowError("VALIDATION_ERROR", "消息中的 TMDB 身份互相冲突")
        tmdb_id, media_type = int(link[2]), media_type or link[1]
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"(?:提取码|访问码|密码|password)\s*[:：=]?\s*\S+", " ", text, flags=re.I)
    text = " ".join(text.split()).strip()
    return {
        key: value
        for key, value in (("tmdb_id", tmdb_id), ("season", season), ("media_type", media_type or None), ("hint_text", text or None))
        if value is not None
    }


class _CatalogCache:
    def __init__(self, catalog):
        self.catalog = catalog
        self.searches, self.details_cache = {}, {}

    async def search(self, media_type, title, year):
        key = media_type, title, year
        if key not in self.searches:
            self.searches[key] = await self.catalog.search(*key)
        return self.searches[key]

    async def details(self, media_type, tmdb_id):
        key = media_type, tmdb_id
        if key not in self.details_cache:
            self.details_cache[key] = await self.catalog.details(*key)
        return self.details_cache[key]


def _inputs(entry):
    parents = tuple(PurePosixPath(entry["relative_path"]).parts[:-1])
    parsed = parse_media_name(entry["name"], parents)
    parent = parse_media_name("", parents)
    titles = (parent.title,) if parent.title and parent.title != parsed.title else ()
    return parsed, parents, titles


async def recognize_entries(entries, matcher, policy, *, recognition=None, season_mappings=()):
    hints = recognition_hints(**(recognition or {}))
    videos = [(entry, *_inputs(entry)) for entry in entries if entry.get("kind") == "video"]
    named_groups = {(normalized_title(parsed.title), parsed.year, parsed.explicit_tmdb_ids) for _, parsed, _, _ in videos if parsed.title}
    matcher = MediaMatcher(_CatalogCache(matcher.catalog))
    prepared = []
    observations = defaultdict(set)
    for entry, parsed, parents, titles in videos:
        # A message identifies one work. Do not stamp it across a mixed collection.
        applicable = len(named_groups) <= 1
        problems = []
        if applicable:
            if (season := hints.get("season")) is not None:
                if parsed.season_episodes and any(number != season for number, _ in parsed.season_episodes):
                    problems.append("SEASON_HINT_CONFLICT")
                elif not parsed.season_episodes:
                    parsed = parse_media_name(entry["name"], (*parents, f"S{season:02d}"))
            if text := hints.get("hint_text"):
                hint = parse_media_name(text)
                titles = tuple(dict.fromkeys((*titles, *((hint.title,) if hint.title else ()))))
                parsed = replace(parsed, title=parsed.title or hint.title, year=parsed.year if parsed.year is not None else hint.year)
            if identifier := hints.get("tmdb_id"):
                identities = tuple(sorted({*parsed.explicit_tmdb_ids, identifier}))
                parsed = replace(parsed, explicit_tmdb_ids=identities, explicit_tmdb_id=identities[0] if len(identities) == 1 else None)
        key = (normalized_title(parsed.title), parsed.year, parsed.explicit_tmdb_ids, parents)
        observations[key].update(parsed.season_episodes)
        prepared.append((entry, parsed, titles, key, problems, hints.get("media_type") if applicable else None))
    for entry, parsed, titles, key, problems, media_type in prepared:
        entry["observed_episodes"] = [{"season": season, "episode": episode} for season, episode in parsed.season_episodes]
        if problems:
            entry.update(
                title=parsed.title,
                year=parsed.year,
                tmdb_id=None,
                media_type=None,
                canonical=None,
                episodes=[],
                decision="review",
                reasons=problems,
                candidates=[],
                confidence=0,
            )
            continue
        match = await matcher.resolve(
            parsed,
            confidence=policy.confidence,
            margin=policy.margin,
            observations=tuple(sorted(observations[key])),
            titles=titles,
            media_type=media_type,
            unresolved_episode=has_unmapped_episode(entry["name"], parsed),
            season_mappings=season_mappings,
        )
        canonical = match.canonical or {}
        entry.update(
            title=canonical.get("title") or parsed.title,
            year=canonical.get("year") or parsed.year,
            media_type=canonical.get("media_type"),
            tmdb_id=canonical.get("tmdb_id"),
            decision=match.decision,
            episodes=[asdict(episode) for episode in match.evidence.episodes],
            canonical=canonical,
            quality=parsed.quality,
            candidates=list(match.candidates),
            reasons=list(match.evidence.reasons),
            confidence=match.evidence.confidence,
        )
        entry["media_hint"] = media_hint(entry)
        if canonical:
            entry["group_key"] = f"{entry['media_type']}:{entry['tmdb_id']}"
