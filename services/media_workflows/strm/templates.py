"""Validate STRM filename fields before a profile is saved."""

import re
from pathlib import PurePosixPath
from string import Formatter

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.library.naming import format_episode_span
from services.media_workflows.strm.paths import relative_parts

DEFAULT_FILENAME_TEMPLATE = "{title}.S{season:02d}E{episode:02d}"


def validate_filename_template(template: str) -> str:
    if not template or len(template) > 512:
        raise ValueError("expected a nonempty filename template")
    try:
        if len(relative_parts(template.replace(":", ""))) != 1:
            raise ValueError
        for _, field, spec, conversion in Formatter().parse(template):
            if field is None:
                continue
            if conversion or field not in {"title", "year", "season", "episode", "original_name", "resolution"}:
                raise ValueError
            if spec and (field not in {"year", "season", "episode"} or not re.fullmatch(r"(?:0?[1-9]|0?1[0-6])?d", spec)):
                raise ValueError
    except (MediaWorkflowError, ValueError, TypeError):
        raise ValueError("invalid STRM filename template or format") from None
    return template


def render_organized_filename(template: str, match: dict, original_name: str) -> str:
    """Render one basename from the fixed analysis without interpreting cloud paths."""
    canonical = match["evidence"].get("canonical") or {}
    if template == DEFAULT_FILENAME_TEMPLATE and (match.get("media_type") or canonical.get("media_type")) == "movie":
        template = "{title} ({year})" if canonical.get("year") is not None else "{title}"
    fields = Formatter().parse(validate_filename_template(template))
    episodes = [(entry["season"], entry["episode"]) for entry in match["episodes"]]
    seasons = {season for season, _ in episodes}
    values = {
        "title": canonical.get("title"),
        "year": canonical.get("year"),
        "season": episodes[0][0] if len(seasons) == 1 else None,
        "episode": min(ep for _, ep in episodes) if len(seasons) == 1 else None,
        "original_name": PurePosixPath(original_name).stem,
        "resolution": match["evidence"].get("quality", {}).get("resolution"),
    }
    for name, value in values.items():
        if isinstance(value, str):
            values[name] = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", value).strip(" .")
    if any(field is not None and values[field] in (None, "") for _, field, _, _ in fields):
        raise MediaWorkflowError("ANALYSIS_REVIEW_REQUIRED", "已确认分析缺少 STRM 命名字段")
    if template == DEFAULT_FILENAME_TEMPLATE:
        numbers = sorted({episode for _, episode in episodes})
        rendered = f"{values['title']}.{format_episode_span(values['season'], numbers)}"
    else:
        rendered = template.format_map(values)
    if not rendered.casefold().endswith(".strm"):
        rendered += ".strm"
    if len(relative_parts(rendered)) != 1:
        raise MediaWorkflowError("ANALYSIS_REVIEW_REQUIRED", "STRM 命名结果不是单个文件名")
    return rendered
