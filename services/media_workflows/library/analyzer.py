"""Analyze frozen own-drive metadata in bounded restartable passes."""

import re
from collections import OrderedDict
from dataclasses import asdict
from pathlib import PurePosixPath

from domain.media_workflows.library import MediaEvidence, ParsedName
from domain.media_workflows.models import JobClaim
from domain.media_workflows.policies import QualityPolicy, evaluate_quality
from services.media_workflows.config import MatchConfig, SubscriptionQuality
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.matcher import MatchResult, MediaMatcher
from services.media_workflows.library.parser import (
    SUBTITLE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    extension,
    has_unmapped_episode,
    normalized_title,
    parse_media_name,
)
from services.media_workflows.stores.analysis import AnalysisStore, group_key

_SUBTITLE_LANGUAGE = re.compile(r"(?:[._ -](?:zh[-_](?:hans|hant|cn|tw)|chi|chs|cht|eng|简体|繁体|简中|繁中|中字|中文))+$", re.I)
_BATCH_SIZE = 100
_CACHE_MAX = 256


def _original(parsed: ParsedName, source: dict) -> dict:
    return {
        "title": parsed.title,
        "title_key": normalized_title(parsed.title),
        "year": parsed.year,
        "episodes": [{"season": season, "episode": episode} for season, episode in parsed.season_episodes],
        "media_type": "tv" if parsed.season_episodes or has_unmapped_episode(source["name"], parsed) else None,
        "explicit_tmdb_id": parsed.explicit_tmdb_id,
        "explicit_tmdb_ids": list(parsed.explicit_tmdb_ids),
        "source_name": source["name"],
    }


def _prepare(source: dict, mode: str, policy: QualityPolicy, match_policy: MatchConfig) -> dict:
    path = PurePosixPath(source["relative_path"])
    parent = path.parent.as_posix() if len(path.parts) > 1 else ""
    parsed = parse_media_name(source["name"], path.parts[:-1])
    original = _original(parsed, source)
    ext = extension(source["name"])
    kind = "video" if ext in VIDEO_EXTENSIONS else "subtitle" if ext in SUBTITLE_EXTENSIONS else "other"
    stem = source["name"].rsplit(".", 1)[0]
    if kind == "subtitle":
        stem = _SUBTITLE_LANGUAGE.sub("", stem)
    reason = "RAW_ANALYSIS" if mode == "raw" else "UNSUPPORTED_EXTENSION" if kind == "other" else "AWAITING_CATALOG"
    return {
        "metadata": source,
        "decision": "review" if kind == "video" else "ignored",
        "evidence": {
            "original": original,
            "title_key": original["title_key"],
            "canonical": None,
            "kind": kind,
            "quality": parsed.quality,
            "quality_decision": asdict(
                evaluate_quality(MediaEvidence(parsed.title, parsed.year, (), parsed.quality, 0, ()), policy, size_bytes=source.get("size"))
            ),
            "match_policy": {"confidence": match_policy.confidence, "margin": match_policy.margin, "config_revision": policy.revision},
            "source_directory": parent,
            "reasons": [reason],
            "candidates": [],
            "companion_key": f"{parent}/{normalized_title(stem)}",
            "stage": kind if mode == "tmdb" and kind != "other" else "done",
        },
    }


def _resolved(item: dict, result: MatchResult) -> dict:
    canonical = result.canonical
    evidence = item["evidence"]
    evidence.update(
        canonical=canonical,
        stage="done",
        reasons=list(result.evidence.reasons),
        candidates=list(result.candidates),
        title_key=normalized_title(canonical["title"]) if canonical is not None else evidence["original"]["title_key"],
    )
    item.update(
        decision=result.decision,
        confidence=result.evidence.confidence,
        episodes=[{"season": entry.season, "episode": entry.episode} for entry in result.evidence.episodes],
        tmdb_id=canonical["tmdb_id"] if canonical else None,
        media_type=canonical["media_type"] if canonical else None,
        group_key=group_key(canonical, item["match_id"]),
    )
    return item


class Analyzer:
    def __init__(self, store: AnalysisStore, matcher: MediaMatcher) -> None:
        self.store = store
        self.matcher = matcher

    async def run(
        self,
        claim: JobClaim,
        snapshot_id: str,
        mode: str,
        *,
        config_revision: int | None = None,
        config_snapshot: dict | None = None,
    ) -> str:
        if config_revision is None or config_snapshot is None:
            job = await self.store.jobs.execution_details(claim)
            config_revision, config_snapshot = job["config_revision"], job["config_snapshot"]
        match_policy = MatchConfig.model_validate(config_snapshot.get("match", {}))
        quality = SubscriptionQuality.model_validate(config_snapshot.get("subscription_defaults", {}).get("quality", {}))
        quality_policy = quality.at_revision(config_revision)
        analysis_id = await self.store.begin(claim, snapshot_id, mode)
        while files := await self.store.unparsed_files(analysis_id, limit=_BATCH_SIZE):
            await self.store.stage_parsed(claim, analysis_id, [_prepare(file, mode, quality_policy, match_policy) for file in files])
        await self._match_videos(claim, analysis_id, match_policy, config_snapshot.get("season_mappings", ()))
        await self._match_subtitles(claim, analysis_id)
        await self.store.finish(claim, analysis_id)
        return analysis_id

    async def _match_videos(self, claim: JobClaim, analysis_id: str, policy: MatchConfig, season_mappings=()) -> None:
        matched = OrderedDict()
        observations = OrderedDict()
        while files := await self.store.pending(analysis_id, "video", limit=_BATCH_SIZE):
            updated = []
            for file in files:
                original = file["evidence"]["original"]
                episodes = tuple((item["season"], item["episode"]) for item in original["episodes"])
                parsed = ParsedName(
                    original["title"],
                    original["year"],
                    episodes,
                    file["evidence"]["quality"],
                    original["explicit_tmdb_id"],
                    tuple(original.get("explicit_tmdb_ids", ())),
                )
                title_key = original["title_key"], original["year"]
                if title_key not in observations:
                    observations[title_key] = await self.store.observations(analysis_id, original)
                    if len(observations) > _CACHE_MAX:
                        observations.popitem(last=False)
                unresolved = has_unmapped_episode(file["metadata"]["name"], parsed)
                key = title_key, parsed.explicit_tmdb_id, parsed.explicit_tmdb_ids, episodes, unresolved
                if key not in matched:
                    matched[key] = await self.matcher.resolve(
                        parsed,
                        confidence=policy.confidence,
                        margin=policy.margin,
                        observations=observations[title_key],
                        unresolved_episode=unresolved,
                        season_mappings=season_mappings,
                    )
                    if len(matched) > _CACHE_MAX:
                        matched.popitem(last=False)
                updated.append(_resolved(file, matched[key]))
            await self.store.save_matches(claim, analysis_id, updated)

    async def _match_subtitles(self, claim: JobClaim, analysis_id: str) -> None:
        while files := await self.store.pending(analysis_id, "subtitle", limit=_BATCH_SIZE):
            for file in files:
                evidence = file["evidence"]
                main = await self.store.subtitle_main(analysis_id, evidence)
                evidence["stage"] = "done"
                if main is None:
                    evidence["reasons"] = ["SUBTITLE_MAIN_UNRESOLVED"]
                    continue
                evidence.update(
                    canonical=main["evidence"]["canonical"],
                    companion_match_id=main["match_id"],
                    reasons=["SUBTITLE_MAIN_BASENAME_MATCH"],
                    title_key=main["evidence"]["title_key"],
                )
                file.update({field: main[field] for field in ("media_type", "tmdb_id", "episodes", "group_key", "confidence", "decision")})
            await self.store.save_matches(claim, analysis_id, files)

    async def handle(self, execution: JobExecution) -> JobOutcome:
        body = execution.job["input"]
        if "subscription_context" in body:
            from services.media_workflows.subscriptions.analysis import analyze_subscription

            return JobOutcome("succeeded", result={"analysis_id": await analyze_subscription(self.store, execution)})
        analysis_id = await self.run(
            execution.claim,
            body["snapshot_id"],
            body["mode"],
            config_revision=execution.job["config_revision"],
            config_snapshot=execution.job["config_snapshot"],
        )
        return JobOutcome("succeeded", result={"analysis_id": analysis_id})
