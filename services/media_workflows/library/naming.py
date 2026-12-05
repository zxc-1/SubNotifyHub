"""Render safe path segments and episode markers for media organization and STRM."""

import re
import unicodedata
from collections.abc import Sequence
from pathlib import PureWindowsPath
from string import Formatter

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.library.rename_templates import render_filename

BAD_NAME = re.compile(r'[/\\<>:"|?*\x00-\x1f\x7f]')
INTEGER_FIELDS = {"year", "season", "episode", "episode_end", "tmdb_id"}
_FORMAT = re.compile(r"(?:0?[1-9]|0?1[0-6])?d")
TEMPLATE_INPUTS = {
    "title": "Title",
    "year": 2026,
    "season": 1,
    "episode": 4,
    "episode_end": 5,
    "episode_span": "S01E04-E05",
    "original_name": "Original.S01E04",
    "extension": ".mkv",
    "media_type": "tv",
    "tmdb_id": 1,
    "resolution": "1080p",
    "video_codec": "h264",
    "quality": "1080p",
    "hdr": "HDR",
    "source": "WEB-DL",
    "format": "h264",
    "codec": "h264",
    "audio": "AAC",
    "audio_codec": "AAC",
    "language": "zh",
    "subtitle": "zh",
    "group": "Group",
    "episode_title": "Episode",
    "month": 1,
    "day": 1,
}
OPTIONAL_FILENAME_FIELDS = {
    "quality",
    "resolution",
    "hdr",
    "source",
    "format",
    "codec",
    "video_codec",
    "audio",
    "audio_codec",
    "language",
    "subtitle",
    "group",
    "episode_title",
    "month",
    "day",
}


def segment(value: str, *, allow_empty: bool = False) -> str:
    value = unicodedata.normalize("NFKC", value)
    if not value and allow_empty:
        return value
    if not value.strip() or value.endswith((" ", ".")) or BAD_NAME.search(value) or PureWindowsPath(value).is_reserved() or len(value.encode("utf-8")) > 255:
        raise MediaWorkflowError("ORGANIZATION_NAMING_INVALID", "整理目录或文件名不符合要求")
    return value


def render_segment(template: str, values: dict, *, optional: bool = False) -> str:
    try:
        if len(template) > 512:
            raise ValueError
        for _, field, spec, conversion in Formatter().parse(template):
            if field is not None and (
                field not in values or values[field] is None or conversion or spec and (field not in INTEGER_FIELDS or _FORMAT.fullmatch(spec) is None)
            ):
                raise ValueError
        return segment(template.format_map(values), allow_empty=optional)
    except (KeyError, TypeError, ValueError):
        raise MediaWorkflowError("ORGANIZATION_NAMING_INVALID", "整理模板包含未支持字段或缺失必需信息") from None


def validate_naming_template(template: str, media_type: str) -> None:
    sample = dict(TEMPLATE_INPUTS)
    if media_type == "movie":
        sample.update(media_type="movie", season=None, episode=None, episode_end=None, episode_span="")
    try:
        render_media_filename(template, sample, "Original.S01E04.mkv")
    except MediaWorkflowError:
        raise ValueError("命名模板有无效字段、格式或路径") from None


def render_media_filename(template: str, values: dict, original: str) -> str:
    try:
        for _, field, _, _ in Formatter().parse(template):
            if field is not None and field != "num" and values.get(field) is None and field not in OPTIONAL_FILENAME_FIELDS:
                raise ValueError("missing required filename value")
        return segment(render_filename(template, values, original))
    except (ValueError, KeyError, TypeError):
        raise MediaWorkflowError("ORGANIZATION_NAMING_INVALID", "整理模板包含未支持字段或缺失必需信息") from None


# Keep each inclusive range within the parser's bounded expansion.
MAX_EPISODE_RANGE_DELTA = 100


def format_episode_span(season: int, episode_numbers: Sequence[int]) -> str:
    """Format a nonempty, ordered set of episodes from one season."""
    first = previous = episode_numbers[0]
    parts = [f"S{season:02d}E{first:02d}"]
    for episode in episode_numbers[1:]:
        if episode != previous + 1:
            if previous != first:
                parts.append(f"-E{previous:02d}")
            parts.append(f"E{episode:02d}")
            first = episode
        elif episode - first == MAX_EPISODE_RANGE_DELTA:
            parts.append(f"-E{episode:02d}")
            first = episode
        previous = episode
    if previous != first:
        parts.append(f"-E{previous:02d}")
    return "".join(parts)
