from __future__ import annotations

import re
from typing import Any

_CF_OPT_FIELD_RE = re.compile(r"(?P<key>cType|cRay|cZone|cH|cvId|cUPMDTk|fa)\s*:\s*(?P<quote>['\"])(?P<value>.*?)(?P=quote)", re.S)


def _extract_cf_chl_opt(html: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for match in _CF_OPT_FIELD_RE.finditer(html or ""):
        values[match.group("key")] = match.group("value")
    return values


def _looks_like_cf_challenge(*, html: str, headers: dict[str, Any]) -> bool:
    lowered = str(html or "").lower()
    normalized_headers = {str(k).lower(): str(v).strip().lower() for k, v in dict(headers or {}).items()}
    return bool(
        normalized_headers.get("cf-mitigated") == "challenge"
        or "just a moment" in lowered
        or "challenges.cloudflare.com" in lowered
        or "_cf_chl_opt" in lowered
    )


class CloudflareJsSolver:
    name = "cloudflare_js"

    async def solve(self, ctx):  # type: ignore[no-untyped-def]
        html = str(ctx.get("html") or "")
        headers = dict(ctx.get("headers") or {})
        if not _looks_like_cf_challenge(html=html, headers=headers):
            return self._failure("not_cf_js_challenge", site_state_updates={})

        cf_opt = _extract_cf_chl_opt(html)
        lowered = html.lower()
        challenge_type = str(cf_opt.get("cType") or "").strip().lower()
        has_turnstile = "turnstile/v0" in lowered or "challenges.cloudflare.com/turnstile" in lowered or "render=explicit" in lowered
        failure_reason = "interactive_turnstile_required" if challenge_type == "interactive" or has_turnstile else "cf_http_js_solver_unavailable"
        site_state_updates: dict[str, object] = {
            "cf_js_probe_seen": True,
            "cf_http_only_attempted": True,
        }
        if challenge_type:
            site_state_updates["cf_challenge_type"] = challenge_type
        for source_key, state_key in (("cRay", "cf_ray"), ("cH", "cf_challenge_hash"), ("cZone", "cf_zone"), ("cvId", "cf_challenge_version")):
            value = str(cf_opt.get(source_key) or "").strip()
            if value:
                site_state_updates[state_key] = value
        if has_turnstile:
            site_state_updates["cf_turnstile_required"] = True
        if failure_reason == "interactive_turnstile_required":
            site_state_updates["cf_http_only_failure"] = "interactive_turnstile_required"

        return self._failure(failure_reason, site_state_updates=site_state_updates)

    def _failure(self, reason: str, *, site_state_updates: dict[str, object]) -> dict[str, object]:
        return {
            "solver_name": self.name,
            "solver_ok": False,
            "allow_replay": False,
            "cookies_to_set": {},
            "site_state_updates": site_state_updates,
            "extra_headers": {},
            "max_replay": 0,
            "solver_failure_reason": reason,
        }
