"""HDHive page data extraction."""

from __future__ import annotations

import json
import re
from typing import Optional

_SECURITY_CHALLENGE_REDIRECT_RE = re.compile(r"NEXT_REDIRECT;[^;]*;(?P<path>/security-check(?:\?[^;\"]*)?);\d+;")


def decode_nextjs_data(html: str) -> str:
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', html, re.DOTALL)
    if not chunks:
        return ""
    combined = "".join(chunks)
    decoded = combined.encode("raw_unicode_escape").decode("unicode_escape")
    try:
        return decoded.encode("latin-1").decode("utf-8")
    except (UnicodeDecodeError, UnicodeEncodeError):
        return decoded


def extract_security_challenge_path(html: str) -> Optional[str]:
    decoded = decode_nextjs_data(html)
    if not decoded:
        return None
    match = _SECURITY_CHALLENGE_REDIRECT_RE.search(decoded)
    return match.group("path") if match else None


def extract_resource_page_payload(html: str, *, slug: str) -> Optional[dict]:
    """Extract the direct-resource Flight props without discarding its error."""

    decoded = decode_nextjs_data(html)
    normalized_slug = str(slug or "").strip()
    if not decoded or not normalized_slug:
        return None

    marker = f'"slug":{json.dumps(normalized_slug, ensure_ascii=False)}'
    search_from = 0
    decoder = json.JSONDecoder()
    while True:
        marker_index = decoded.find(marker, search_from)
        if marker_index < 0:
            return None
        object_start = decoded.rfind("{", 0, marker_index)
        if object_start >= 0:
            try:
                value, _end = decoder.raw_decode(decoded[object_start:])
            except json.JSONDecodeError:
                value = None
            if isinstance(value, dict) and str(value.get("slug") or "") == normalized_slug and "error" in value:
                return value
        search_from = marker_index + len(marker)


def extract_resource_page_data(html: str, *, slug: str) -> Optional[dict]:
    """Extract the current direct-resource page's ``data`` Flight prop."""

    payload = extract_resource_page_payload(html, slug=slug)
    if payload is None:
        return None
    data = payload.get("data")
    return data if isinstance(data, dict) else None


def extract_ssr_data(html: str) -> Optional[dict]:
    decoded = decode_nextjs_data(html)
    if not decoded:
        return None

    idx = decoded.find('"groupData":{')
    if idx < 0:
        return None

    start = decoded.index("{", idx + 12)
    raw = decoded[start:]

    depth = 0
    end = 0
    for i, ch in enumerate(raw):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break

    if end == 0:
        return None

    try:
        return json.loads(raw[:end])
    except json.JSONDecodeError:
        return None


def extract_media_info(group_data: dict) -> dict:
    """Extract media title/year/type from grouped resource data.

    HDHive groupData items contain nested `movie` or `tv` objects. Movies use
    `title/original_title`, while TV uses `name/original_name`.

    We keep the output key `name` for compatibility with existing callers.
    """
    info = {"name": "", "year": "", "type": ""}

    def _strip_year_suffix(text: str) -> tuple[str, str]:
        """Return (title, year) parsed from strings like '过家家 (2026)'."""
        t = (text or "").strip()
        if not t:
            return "", ""
        m = re.match(r"^(?P<title>.*?)\s*[（(]\s*(?P<year>\d{4})[^）)]*[)）]\s*$", t)
        if m:
            return (m.group("title") or "").strip(), (m.group("year") or "").strip()
        return t, ""

    for resources in group_data.values():
        if not resources:
            continue

        res = resources[0]
        tv = res.get("tv") or {}
        movie = res.get("movie") or {}

        if tv:
            info["type"] = "tv"
            info["name"] = tv.get("name") or tv.get("original_name") or ""
            date = tv.get("first_air_date") or tv.get("air_date") or ""
        elif movie:
            info["type"] = "movie"
            info["name"] = movie.get("title") or movie.get("original_title") or movie.get("name") or ""
            date = movie.get("release_date") or movie.get("air_date") or ""
        else:
            # Extremely defensive fallback: some items may only have a top-level title.
            parsed_title, parsed_year = _strip_year_suffix(res.get("title", ""))
            info["name"] = parsed_title
            info["year"] = parsed_year
            return info

        # Year: prefer explicit date, else parse from resource title.
        if date and len(date) >= 4:
            info["year"] = date[:4]
        else:
            _, parsed_year = _strip_year_suffix(res.get("title", ""))
            info["year"] = parsed_year

        # Final fallback for title if still missing.
        if not info["name"]:
            parsed_title, _ = _strip_year_suffix(res.get("title", ""))
            info["name"] = parsed_title

        if info["name"] or info["year"]:
            break

    return info
