from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_HTML_RE = re.compile(r"</?(?:html|body|head|script|div|span|p|br|pre|table|title)\b", re.IGNORECASE)
_IMAGE_PATH_RE = re.compile(r"\.(?:jpe?g|png|webp|gif)$", re.IGNORECASE)
_SECRET_PATTERNS = (
    re.compile(r"(?i)\bauthorization\s*:\s*[^\s;]+(?:\s+[^\s;]+)?"),
    re.compile(r"(?i)\bset-cookie\s*:\s*[^\s;]+"),
    re.compile(r"(?i)\bcookie\s*:\s*[^\s;]+"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?i)\b(token|api_key|password)=([^&\s;]+)"),
    re.compile(r"://([^/\s:@]+):([^/\s@]+)@"),
)


def _strip_controls(value: str) -> str:
    return _CONTROL_RE.sub(" ", value).strip()


def sanitize_external_meta_url(value: Any, purpose: str = "") -> str:
    del purpose
    text = _strip_controls(str(value or ""))
    if not text or len(text) > 2048:
        return ""
    parsed = urlsplit(text)
    if parsed.scheme.lower() not in {"http", "https"}:
        return ""
    if not parsed.netloc:
        return ""
    if parsed.username or parsed.password:
        return ""
    return text


def is_image_path_url(url: str) -> bool:
    try:
        path = urlsplit(url).path
    except ValueError:
        return False
    return bool(_IMAGE_PATH_RE.search(path))


def sanitize_external_meta_error(exc_or_text: Any) -> str:
    fallback = type(exc_or_text).__name__ if isinstance(exc_or_text, BaseException) else "provider_error"
    text = str(exc_or_text).strip()
    if not text:
        text = fallback
    text = _strip_controls(text)
    lowered = text.lower()
    if "403 forbidden" in lowered or "status/403" in lowered:
        return "provider_blocked"
    if "404 not found" in lowered or "status/404" in lowered:
        return "not_found"
    if _HTML_RE.search(text):
        return "provider_error"
    for pattern in _SECRET_PATTERNS:
        if pattern.pattern.startswith("://"):
            text = pattern.sub("://[redacted]@", text)
        elif "(token|api_key|password)" in pattern.pattern:
            text = pattern.sub(lambda m: f"{m.group(1)}=[redacted]", text)
        else:
            text = pattern.sub("[redacted]", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        text = fallback
    if len(text) > 200:
        text = text[:200].rstrip()
    return text


def sanitize_external_metadata_object(meta: Any) -> Any:
    meta.provider_url = sanitize_external_meta_url(getattr(meta, "provider_url", ""), "providerUrl")
    meta.cover_url = sanitize_external_meta_url(getattr(meta, "cover_url", ""), "coverUrl")
    meta.sample_video_url = sanitize_external_meta_url(getattr(meta, "sample_video_url", ""), "sampleVideoUrl")
    meta.preview_urls = [url for url in (sanitize_external_meta_url(item, "previewUrls") for item in list(getattr(meta, "preview_urls", []) or [])) if url]
    return meta
