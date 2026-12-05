"""Expose complete share recognition to an interactive subscription entry."""

import asyncio
import hashlib
import json
from collections import defaultdict
from pathlib import PurePosixPath

from application.usecases.media_workflows.subscriptions import require_subscription_scope
from application.usecases.share_resolver.signatures import compute_share_file_sig, compute_share_file_sig_v1
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.season_mapping import mapped_episodes, mappings_for
from services.media_workflows.config import MediaConfig
from services.media_workflows.library.recognition import recognition_hints
from services.media_workflows.library.share_analysis import _credential


def _signature(credential, videos):
    best = max(videos, key=lambda entry: (entry.get("size") or 0, entry["id"]))
    facts = {
        "best_file_id": best["id"],
        "best_size": best.get("size"),
        "video_count": len(videos),
        "filename": best["name"],
        "dir_path": list(PurePosixPath(best["relative_path"]).parts[:-1]),
        "fallback": False,
    }
    inputs = {"share_code": credential["share_code"], "receive_code": credential["receive_code"], "best": facts}
    content = {
        **credential,
        "videos": sorted((entry["id"], entry.get("size") or 0, entry["relative_path"], entry.get("sha1") or "") for entry in videos),
    }
    signature = "mw1:" + hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return signature, compute_share_file_sig(**inputs), compute_share_file_sig_v1(**inputs)


def _cached_identity(cached, signature, v2_signature, legacy_signature, videos, confidence):
    if not cached or cached.get("strength", "strong") not in {"strong", "medium"}:
        return None
    expected = cached.get("file_sig")
    if expected:
        current = signature if expected.startswith("mw1:") else v2_signature.split(":")[1] if expected.startswith("v2:") else legacy_signature
        expected = expected.split(":")[1] if expected.startswith("v2:") else expected
        if expected != current:
            return None
    identity = cached.get("media_type"), cached.get("tmdb_id")
    conflicts = {"TMDB_YEAR_CONFLICT", "TMDB_ID_CONFLICT", "SEASON_CAPACITY_CONFLICT", "SEASON_HINT_CONFLICT", "TITLE_EVIDENCE_CONFLICT"}
    for entry in videos:
        if conflicts.intersection(entry.get("reasons", ())):
            return None
        choices = [entry["canonical"]] if entry.get("canonical") else entry.get("candidates", ())
        candidate = next((row for row in choices if (row.get("media_type"), row.get("tmdb_id")) == identity), None)
        if candidate is None or candidate.get("confidence", entry.get("confidence", 0)) < confidence or conflicts.intersection(candidate.get("reasons", ())):
            return None
    return identity


_INSPECT_FAILURES = {
    "SCAN_INCOMPLETE": "share_scan_incomplete",
    "SHARE_SOURCE_EXPIRED": "share115_expired",
    "SHARE_ACCESS_REJECTED": "share115_bad_code",
    "SHARE_ACCESS_REQUIRED": "share115_permission",
}


async def _inspect_share(runtime, credential, saved, config, recognition):
    """The share manifest, or the entry-facing failure that replaces it."""
    try:
        async with asyncio.timeout(config.search.budget_seconds):
            return await runtime.share_workbench.inspect(credential, saved["values"], saved["revision"], recognition=recognition), None
    except TimeoutError:
        return None, {"ok": False, "reason": "share115_temp_unavailable"}
    except MediaWorkflowError as error:
        if error.code not in {*_INSPECT_FAILURES, "SHARE_SOURCE_UNAVAILABLE"}:
            raise
        return None, {"ok": False, "reason": _INSPECT_FAILURES.get(error.code, "share115_temp_unavailable")}


def _entry_seasons(entry, season_mappings, key) -> set:
    observed = entry.get("episodes")
    if observed:
        return {episode["season"] for episode in observed}
    episodes = tuple((episode["season"], episode["episode"]) for episode in entry.get("observed_episodes", []))
    return {season for season, _ in mapped_episodes(episodes, mappings_for(season_mappings, *key))}


def _share_candidates(videos, season_mappings):
    """Every movie or TV identity proposed for the videos, with the seasons the TV ones were seen in."""
    candidates = {}
    candidate_seasons = defaultdict(set)
    for entry in videos:
        for candidate in [entry["canonical"]] if entry.get("canonical") else entry.get("candidates", []):
            key = candidate.get("media_type"), candidate.get("tmdb_id")
            if key[0] in {"movie", "tv"} and key[1]:
                candidates[key] = {**candidate, "score": candidate.get("confidence", entry.get("confidence", 0))}
                if key[0] == "tv":
                    candidate_seasons[key].update(_entry_seasons(entry, season_mappings, key))
    for key, candidate in candidates.items():
        seasons = candidate_seasons[key]
        candidate["season"] = next(iter(seasons)) if len(seasons) == 1 else None
    return candidates, candidate_seasons


async def recognize_share(runtime, actor, url, *, cached_mapping=None, **hints):
    require_subscription_scope(actor)
    saved = await runtime.config.get()
    config = MediaConfig.model_validate(saved["values"])
    recognition = recognition_hints(**hints)
    credential = _credential(url, None)
    manifest, failure = await _inspect_share(runtime, credential, saved, config, recognition)
    if failure is not None:
        return failure
    if not manifest["complete"]:
        return {"ok": False, "reason": "share_scan_incomplete"}
    videos = [entry for entry in manifest["entries"] if entry["kind"] == "video"]
    if not videos:
        return {"ok": False, "reason": "share_no_video"}
    signature, v2_signature, legacy_signature = _signature(credential, videos)
    confirmed = [entry for entry in videos if entry.get("tmdb_id") and entry["decision"] in {"auto", "manual"}]
    identities = {(entry["media_type"], entry["tmdb_id"]) for entry in confirmed}
    candidates, candidate_seasons = _share_candidates(videos, saved["values"]["season_mappings"])
    # An unidentified file may be a second work. A confirmed majority cannot bind it.
    single = len(identities) == 1 and len(confirmed) == len(videos)
    cached_identity = _cached_identity(cached_mapping, signature, v2_signature, legacy_signature, videos, config.match.confidence)
    if cached_identity:
        single = True
    primary = confirmed[0] if confirmed else videos[0]
    seasons = set().union(*candidate_seasons.values()) if candidate_seasons else set()
    result = {
        "ok": single,
        "reason": None if single else "need_pick" if candidates else "no_candidates",
        "from": "auto",
        "share_code": credential["share_code"],
        "receive_code": credential["receive_code"],
        "filename": primary["name"],
        "title": primary["title"],
        "year": primary.get("year"),
        "share_title": primary["title"],
        "media_type": primary.get("media_type"),
        "season": next(iter(seasons)) if len(seasons) == 1 else None,
        "candidates": list(candidates.values())[:8],
        "decision": "auto" if single else "need_manual_pick",
        "decision_code": "COMPLETE_SHARE_IDENTITY" if single else "SHARE_IDENTITY_REVIEW_REQUIRED",
        "file_sig": signature,
    }
    if single:
        result.update(tmdb_id=primary["tmdb_id"], picked=primary["canonical"])
    if cached_identity:
        selected = candidates[cached_identity]
        result.update(
            tmdb_id=selected["tmdb_id"],
            media_type=selected["media_type"],
            title=selected["title"],
            year=selected.get("year"),
            season=selected["season"],
            picked=selected,
            **{"from": "cache_verified"},
        )
    return result
