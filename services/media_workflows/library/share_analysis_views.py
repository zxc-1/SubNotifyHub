"""Shared projections for durable share analysis manifests."""

from collections import Counter, defaultdict
from copy import deepcopy

from services.media_workflows.library.analyzer import _prepare
from services.media_workflows.library.parser import normalized_title
from services.media_workflows.stores.analysis import group_key


def prepare_entry(entry, mode, quality_policy, match_policy):
    prepared = _prepare(entry, mode, quality_policy, match_policy)
    evidence = prepared["evidence"]
    entry.update(
        kind=evidence["kind"],
        quality=evidence["quality"],
        original=evidence["original"],
        candidates=[],
        canonical=None,
        reasons=evidence["reasons"],
        confidence=0.0,
        companion_key=evidence["companion_key"],
        companion_entry_key=None,
        media_hint=evidence["original"]["media_type"] or "unknown",
    )
    if entry["kind"] != "video":
        entry.update(decision="ignored", media_type=None, tmdb_id=None, episodes=[])
        if mode == "tmdb":
            entry.update(group_key=group_key(None, entry["entry_key"]), title=evidence["original"]["title"], year=evidence["original"]["year"])
    return entry


def media_hint(entry):
    if identity := entry.get("manual_identity") or entry.get("canonical"):
        return identity["media_type"]
    if entry.get("kind") != "video":
        return "unknown"
    original = entry.get("original", {})
    if original.get("media_type") == "tv":
        return "tv"
    types = {item.get("media_type") for item in entry.get("candidates", []) if item.get("media_type") in {"movie", "tv"}}
    return next(iter(types)) if len(types) == 1 else "unknown"


def apply_identity(entry, decision, identity, episodes):
    entry["canonical"] = identity if identity and identity.get("tmdb_id") is not None else None
    classification = identity if identity and identity.get("tmdb_id") is None else None
    if classification:
        entry["manual_identity"] = classification
        decision = "review"
    else:
        entry.pop("manual_identity", None)
    original = entry["original"]
    entry.update(
        title=identity["title"] if identity else original["title"],
        year=identity.get("year") if identity else original.get("year"),
        media_type=identity["media_type"] if identity else None,
        tmdb_id=identity.get("tmdb_id") if identity else None,
        decision=decision,
        episodes=deepcopy(episodes),
        confidence=1.0 if identity and not classification else 0.0,
        group_key=group_key(identity, entry["entry_key"]),
    )
    entry["media_hint"] = media_hint(entry)


def link_subtitles(entries):
    videos = defaultdict(list)
    for entry in entries:
        if entry.get("kind") == "video":
            videos[entry["companion_key"]].append(entry)
    for entry in entries:
        if entry.get("kind") != "subtitle" or entry.get("correction") and not entry["correction"].get("companion"):
            continue
        matches = videos[entry["companion_key"]]
        main = matches[0] if len(matches) == 1 else None
        if main is None:
            entry.update(companion_entry_key=None, canonical=None, media_type=None, tmdb_id=None, episodes=[], decision="ignored")
            entry["reasons"] = ["SUBTITLE_MAIN_UNRESOLVED"]
            continue
        entry["companion_entry_key"] = main["entry_key"]
        for key in ("canonical", "media_type", "tmdb_id", "episodes", "group_key", "title", "year", "decision", "confidence", "media_hint"):
            entry[key] = deepcopy(main.get(key))
        if "manual_identity" in main:
            entry["manual_identity"] = deepcopy(main["manual_identity"])
        else:
            entry.pop("manual_identity", None)
        entry["reasons"] = ["SUBTITLE_MAIN_BASENAME_MATCH"]


def quality_summary(entries):
    counts, sizes = {}, {}
    videos = [entry for entry in entries if entry.get("kind") == "video"]
    for key in ("resolution", "hdr", "video_codec"):
        counts[key], sizes[key] = {}, {}
        for entry in videos:
            label = (entry.get("quality") or {}).get(key) or "unknown"
            counts[key][label] = counts[key].get(label, 0) + 1
            sizes[key][label] = sizes[key].get(label, 0) + (entry.get("size") or 0)
    return {"quality_distributions": counts, "quality_bytes": sizes}


def summary(entries, directories):
    kinds = Counter(entry.get("kind") for entry in entries)
    resolved = [entry for entry in entries if entry.get("kind") == "video" and entry["decision"] in {"auto", "manual"}]
    return {
        "files": len(entries),
        "groups": len({entry["group_key"] for entry in entries}),
        "video_count": kinds["video"],
        "subtitle_count": kinds["subtitle"],
        "other_count": kinds["other"],
        "directory_count": len(directories),
        "movie_count": len({entry["group_key"] for entry in resolved if entry.get("media_type") == "movie"}),
        "tv_count": len({entry["group_key"] for entry in resolved if entry.get("media_type") == "tv"}),
        "total_bytes": sum(entry.get("size") or 0 for entry in entries),
        "video_bytes": sum(entry.get("size") or 0 for entry in entries if entry.get("kind") == "video"),
        "subtitle_bytes": sum(entry.get("size") or 0 for entry in entries if entry.get("kind") == "subtitle"),
        "unique_episodes": len({(entry["tmdb_id"], episode["season"], episode["episode"]) for entry in resolved for episode in entry["episodes"]}),
        **quality_summary(entries),
    }


def group_view(key, entries):
    first = next((entry for entry in entries if entry.get("kind") == "video"), entries[0])
    episodes = {(episode["season"], episode["episode"]) for entry in entries if entry.get("kind") == "video" for episode in entry["episodes"]}
    directories = sorted({entry["relative_path"].rsplit("/", 1)[0] if "/" in entry["relative_path"] else "" for entry in entries})
    return {
        "group_key": key,
        "title": first["title"],
        "year": first.get("year"),
        "media_type": first.get("media_type"),
        "media_hint": media_hint(first),
        "tmdb_id": first.get("tmdb_id"),
        "file_count": len(entries),
        "version_files": sum(entry.get("kind") == "video" for entry in entries),
        "total_bytes": sum(entry.get("size") or 0 for entry in entries),
        "seasons": sorted({season for season, _ in episodes}),
        "episode_count": len(episodes),
        "source_directories": directories[:200],
        "source_directories_truncated": len(directories) > 200,
        **quality_summary(entries),
    }


def matches_filter(entry, filters):
    for key, value in filters.items():
        if key == "title":
            titles = (entry.get("title") or entry["name"], entry.get("original", {}).get("title", ""))
            if not any(normalized_title(value) in normalized_title(title) for title in titles):
                return False
        elif entry.get(key) != value:
            return False
    return True
