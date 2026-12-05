"""MediaHelp filename presets shared by the rename tool and organization planner."""

import re
from string import Formatter

PRESETS = {
    "tv_plex": "{title} - S{season:02d}E{episode:02d}.{extension}",
    "tv_simple": "{title}.S{season:02d}E{episode:02d}.{extension}",
    "tv_detailed": "{title}.{year}.S{season:02d}E{episode:02d}.{quality}.{hdr}.{source}.{format}.{audio}.{extension}",
    "tv_chinese": "{title}.第{season}季第{episode}集.{extension}",
    "movie_imdb": "{title} ({year}).{extension}",
    "movie_detailed": "{title}.{year}.{quality}.{hdr}.{source}.{format}.{audio}.{extension}",
    "movie_simple": "{title}.{year}.{extension}",
    "movie_chinese": "{title}.{year}年.{extension}",
    "variety_date": "{title}.{year}{month:02d}{day:02d}.第{episode}期.{extension}",
    "variety_simple": "{title}.第{episode}期.{extension}",
    "variety_detailed": "{title}.{year}.第{episode}期.{quality}.{hdr}.{extension}",
    "anime_simple": "{title}.第{episode:02d}话.{extension}",
    "anime_detailed": "{title}.第{episode:02d}话.{quality}.{hdr}.{extension}",
    "doc_simple": "{title}.{extension}",
    "doc_detailed": "{title}.{year}.{quality}.{hdr}.{source}.{extension}",
    "numbered": "{title}.{episode:03d}.{extension}",
    "date_format": "{title}.{year}-{month:02d}-{day:02d}.{extension}",
    "group_format": "[{group}]{title}.S{season:02d}E{episode:02d}.{extension}",
}


def source_date(original: str) -> dict:
    date = re.search(r"(?<!\d)((?:19|20)\d{2})[.\-]?(0[1-9]|1[0-2])[.\-]?([0-2]\d|3[01])(?!\d)", original)
    return {"month": int(date[2]) if date else None, "day": int(date[3]) if date else None}


def _numbers(original):
    values = re.findall(r"\d+", original)
    chinese = "零一二三四五六七八九"
    for token in re.findall(r"第([零〇一二三四五六七八九十]{1,3})[季集期部话]", original):
        token = token.replace("〇", "零")
        if "十" in token:
            left, right = token.split("十", 1)
            if len(left) <= 1 and len(right) <= 1:
                values.append(str((chinese.index(left) if left else 1) * 10 + (chinese.index(right) if right else 0)))
        elif len(token) == 1:
            values.append(str(chinese.index(token)))
    return values


def render_filename(template, values, original):
    numbers = _numbers(original)
    parts = []
    for literal, field, spec, conversion in Formatter().parse(template):
        parts.append(literal)
        if field is None:
            continue
        if field == "num" and re.fullmatch(r"[1-9]\d{0,3}", spec) and not conversion:
            index = int(spec) - 1
            parts.append(numbers[index] if index < len(numbers) else "")
            continue
        if (
            field not in values
            or conversion
            or spec
            and (field not in {"year", "season", "episode", "episode_end", "tmdb_id", "month", "day"} or not re.fullmatch(r"(?:0?[1-9]|0?1[0-6])?d", spec))
        ):
            raise ValueError("unsupported template variable or numeric format")
        value = values[field]
        parts.append(format(value, spec) if value is not None else "")
    name = re.sub(r"\.{2,}", ".", "".join(parts)).strip(" .")
    if not name or len(name.encode()) > 255 or any(c in '/\\<>:"|?*' or ord(c) < 32 for c in name):
        raise ValueError("invalid generated filename")
    return name
