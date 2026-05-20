from __future__ import annotations

from typing import Any

from crawler.utils.anti_bot import looks_like_sehuatang_safe_gate


def _normalize_headers(headers: dict[str, Any] | None) -> dict[str, str]:
    return {str(k).lower(): str(v).strip().lower() for k, v in dict(headers or {}).items()}


def detect_http_challenge_kind(
    *,
    source: str,
    purpose: str,
    html: str,
    status: int | None,
    headers: dict[str, Any] | None,
    final_url: str,
) -> str | None:
    del purpose, final_url
    source_name = str(source or "").strip().lower()
    body = str(html or "")
    lowered = body.lower()
    normalized_headers = _normalize_headers(headers)

    if source_name == "sehuatang" and ("safeid" in lowered or looks_like_sehuatang_safe_gate(body)):
        return "safe_gate"
    if normalized_headers.get("cf-mitigated") == "challenge":
        return "cf_js_challenge"
    if "just a moment" in lowered and normalized_headers.get("server") == "cloudflare":
        return "cf_js_challenge"
    if status == 403 and "challenges.cloudflare.com" in lowered:
        return "cf_js_challenge"
    return None
