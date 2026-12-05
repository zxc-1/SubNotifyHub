"""Identify inherited corrections and the content they describe."""

from collections.abc import Sequence

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import EpisodeKey
from services.media_workflows.library.matcher import canonical_media


def validated_episodes(values: Sequence[dict], media_type: str, tmdb_id: int | None) -> list[dict]:
    if not isinstance(values, (list, tuple)) or len(values) > 500 or media_type == "movie" and values or media_type == "tv" and not values:
        raise MediaWorkflowError("VALIDATION_ERROR", "电影季集应为空，剧集须明确指定季集")
    try:
        items = {EpisodeKey(media_type, tmdb_id or 1, value["season"], value["episode"]) for value in values}
    except (ValueError, TypeError, KeyError):
        raise MediaWorkflowError("VALIDATION_ERROR", "媒体季集映射不合法") from None
    return [{"season": item.season, "episode": item.episode} for item in sorted(items, key=lambda item: (item.season, item.episode))]


async def correction_identity(catalog, body: dict) -> dict | None:
    media_type, tmdb_id = body.get("media_type"), body.get("tmdb_id")
    title = body.get("title")
    episodes, episode_map = body.get("episodes", []), body.get("episode_map", {})
    if body["decision"] != "manual":
        if media_type is not None or tmdb_id is not None or title is not None or episodes or episode_map:
            raise MediaWorkflowError("VALIDATION_ERROR", "解绑或忽略时请清除媒体身份及季集")
        return None
    unbound = tmdb_id is None and isinstance(title, str) and bool(title.strip())
    if media_type not in {"movie", "tv"} or not unbound and (type(tmdb_id) is not int or tmdb_id < 1):
        raise MediaWorkflowError("VALIDATION_ERROR", "手工识别需要媒体类型和 TMDB ID，未绑定时须填写标题")
    if episodes or not episode_map:
        validated_episodes(episodes, media_type, tmdb_id)
    for values in episode_map.values():
        if values:
            validated_episodes(values, media_type, tmdb_id)
    if unbound:
        return {"title": title.strip(), "media_type": media_type, "tmdb_id": None, "year": None}
    identity = canonical_media(media_type, await catalog.details(media_type, tmdb_id))
    if identity["tmdb_id"] != tmdb_id:
        raise MediaWorkflowError("NOT_FOUND", "TMDB 条目与指定身份不一致")
    return identity


def inherited_correction(evidence, revision):
    correction = evidence.get("correction", {})
    return bool(correction) and (
        correction.get("inherited", False) or not correction.get("id") and revision == 1 and "HUMAN_CORRECTION_PRESERVED" in evidence.get("reasons", ())
    )


def same_file_content(previous, current):
    if any(previous.get(key) != current.get(key) for key in ("binding_id", "file_id", "size")):
        return False
    if previous.get("sha1"):
        return previous["sha1"].casefold() == (current.get("sha1") or "").casefold()
    return all(previous.get(key) == current.get(key) for key in ("parent_id", "name", "modified_at_ms"))
