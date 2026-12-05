"""Freeze share destinations using the same identified-media rules as own-drive files."""

from pathlib import PurePosixPath

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.library.naming import segment
from services.media_workflows.library.parser import VIDEO_EXTENSIONS
from services.media_workflows.library.planner import organization_target


def _kind(leaf):
    return leaf.get("kind") or (
        "video" if PurePosixPath(leaf.get("name") or leaf["relative_path"]).suffix.lstrip(".").casefold() in VIDEO_EXTENSIONS else "other"
    )


def share_targets(entries, organization, *, mode, video_only=False):
    videos = {}
    if mode == "tmdb":
        for leaf in entries:
            if _kind(leaf) != "video" or leaf.get("decision") not in {"auto", "manual"} or not leaf.get("tmdb_id"):
                continue
            match = {
                "decision": leaf["decision"],
                "media_type": leaf["media_type"],
                "tmdb_id": leaf["tmdb_id"],
                "episodes": leaf["episodes"],
                "metadata": {"name": leaf["name"], "size": leaf["size"]},
                "evidence": {"canonical": leaf["canonical"], "quality": leaf.get("quality") or {}},
            }
            videos[leaf["entry_key"]] = (leaf["name"], organization_target(organization, match, naming={}, rename=True))

    result = []
    for leaf in entries:
        kind = _kind(leaf)
        if video_only and kind != "video":
            continue
        target, absolute = leaf["relative_path"], False
        primary = videos.get(leaf.get("entry_key") if kind == "video" else leaf.get("companion_entry_key")) if kind in {"video", "subtitle"} else None
        if primary:
            name, destination = primary
            target, absolute = destination["relative_path"], destination["cloud_absolute"]
            if kind == "subtitle":
                stem = PurePosixPath(name).stem
                subtitle = leaf["name"]
                if not subtitle.casefold().startswith(stem.casefold() + "."):
                    raise MediaWorkflowError("ANALYSIS_REVIEW_REQUIRED", "字幕名称与主视频不匹配")
                path = PurePosixPath(target)
                target = path.with_name(segment(path.stem + subtitle[len(stem) :])).as_posix()
        elif mode == "tmdb" and video_only:
            raise MediaWorkflowError("ANALYSIS_REVIEW_REQUIRED", "请先确认分享视频的 TMDB 身份或使用原样模式")
        result.append({**leaf, "target_relative_path": target, "cloud_absolute": absolute})
    if not result:
        raise MediaWorkflowError("VALIDATION_ERROR", "所选范围没有可生成 STRM 的视频")
    return result
