from __future__ import annotations

import re
from typing import Iterable

from core.logging import get_biz_logger

from .constants import HDHIVE_BASE_URL

biz = get_biz_logger(__name__)


HEX_ACTION_ID = r"[0-9a-f]{40,64}"
RE_BUILD_ID = re.compile(r"\"b\":\"([^\"]+)\"")
RE_BUILD_ID2 = re.compile(r"\"buildId\":\"([^\"]+)\"")
RE_BUILD_ID3 = re.compile(r"/_next/static/([^/]+)/")
RE_STATIC_JS_URL = re.compile(r"(/_next/static/[^\"'<>\\]+\.js)")
RE_STATIC_JS_URL_ESCAPED = re.compile(r"(\\/_next\\/static\\/[^\"'<>\\]+\\.js)")
RE_MANIFEST_JS_PATH = re.compile(r"static/chunks/[^\"'<>\\]+\.js")
RE_ACTION_STRONG: list[re.Pattern[str]] = [
    re.compile(rf"createServerReference\(\"({HEX_ACTION_ID})\""),
    re.compile(rf"createServerActionReference\(\"({HEX_ACTION_ID})\""),
    re.compile(rf"server-reference\"\s*:\s*\"({HEX_ACTION_ID})\""),
]
RE_ACTION_NAMED = re.compile(
    rf'(?:createServerReference|createServerActionReference)\)?\(\s*"({HEX_ACTION_ID})"[^)]{{0,320}}?,\s*"([A-Za-z_][A-Za-z0-9_]*)"\s*\)'
)
RE_ACTION_WEAK = re.compile(rf"\"({HEX_ACTION_ID})\"")


def extract_static_js_urls(html: str) -> set[str]:
    if not html:
        return set()

    urls: set[str] = set(RE_STATIC_JS_URL.findall(html))
    for url in RE_STATIC_JS_URL_ESCAPED.findall(html):
        try:
            urls.add(url.replace("\\/", "/"))
        except Exception:
            continue
    return urls


def extract_build_id(html: str) -> str | None:
    if not html:
        return None

    for rx in (RE_BUILD_ID, RE_BUILD_ID2):
        match = rx.search(html)
        if match:
            build_id = (match.group(1) or "").strip()
            if build_id:
                return build_id

    bad = {
        "chunks",
        "css",
        "media",
        "image",
        "images",
        "webpack",
        "runtime",
        "pages",
        "app",
        "assets",
        "fonts",
    }

    try:
        candidates = RE_BUILD_ID3.findall(html)
    except Exception:
        candidates = []

    for build_id in candidates:
        value = (build_id or "").strip()
        if not value:
            continue
        lower_value = value.lower()
        if lower_value in bad:
            continue
        if len(value) < 6:
            continue
        if "/" in value or "\\" in value:
            continue
        if re.fullmatch(r"[a-z]+", lower_value) and len(lower_value) < 10:
            continue
        return value

    return None


def extract_manifest_chunk_paths(js: str) -> set[str]:
    if not js:
        return set()
    try:
        return set(RE_MANIFEST_JS_PATH.findall(js))
    except Exception:
        return set()


def iter_candidates_from_js(js: str) -> set[str]:
    hits: set[str] = set()

    for pattern in RE_ACTION_STRONG:
        try:
            hits.update(pattern.findall(js))
        except Exception:
            continue

    if hits:
        return hits

    try:
        hits.update(RE_ACTION_WEAK.findall(js))
    except (TypeError, ValueError):
        biz.detail("HDHive action discovery：弱特征 actionId 提取失败，已忽略并继续其他规则。")

    return hits


def extract_strong_action_ids(js: str) -> set[str]:
    hits: set[str] = set()
    for pattern in RE_ACTION_STRONG:
        try:
            hits.update(pattern.findall(js))
        except Exception:
            continue
    return hits


def extract_named_action_ids(js: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    if not js:
        return out
    try:
        matches = RE_ACTION_NAMED.findall(js)
    except (TypeError, ValueError):
        return out
    for action_id, action_name in matches:
        out.setdefault(action_id, set()).add(action_name)
    return out


def fallback_hex_candidates(js: str, *, limit: int) -> set[str]:
    try:
        return set(re.findall(HEX_ACTION_ID, js)[:limit])
    except Exception:
        return set()


def extend_chunks_with_manifest(*, chunks: set[str], build_id: str | None, user_agent: str, warn_message: str) -> set[str]:
    if not build_id:
        return chunks

    manifest_url = f"{HDHIVE_BASE_URL}/_next/static/{build_id}/_buildManifest.js"
    try:
        import httpx

        with httpx.Client(headers={"User-Agent": user_agent}, timeout=20.0) as client:
            response = client.get(manifest_url)
        if response.status_code < 400:
            for path in extract_manifest_chunk_paths(response.text or ""):
                chunks.add("/_next/" + path.lstrip("/"))
    except Exception as exc:
        biz.warn(warn_message, 构建ID=build_id, exc_info=(type(exc), exc, exc.__traceback__))

    return chunks


def order_chunks_by_frequency(html: str, chunks: Iterable[str]) -> list[str]:
    items = []
    for url in chunks:
        try:
            items.append((html.count(url), html.find(url), url))
        except Exception:
            items.append((0, 10**9, url))

    items.sort(key=lambda item: (-int(item[0]), int(item[1]) if item[1] >= 0 else 10**9))
    return [url for _count, _index, url in items]
