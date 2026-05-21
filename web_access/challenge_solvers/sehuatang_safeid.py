from __future__ import annotations

import re

_SAFEID_PATTERNS = (
    re.compile(r"safeid['\"]?\s*[:=]\s*['\"]([^'\"]+)['\"]", re.I),
    re.compile(r"['\"]safeid['\"]\s*[:=]\s*['\"]([^'\"]+)['\"]", re.I),
)


class SehuatangSafeidSolver:
    name = "sehuatang_safeid"

    async def solve(self, ctx):  # type: ignore[no-untyped-def]
        html = str(ctx.get("html") or "")
        safeid = ""
        for pattern in _SAFEID_PATTERNS:
            match = pattern.search(html)
            if match:
                safeid = match.group(1).strip()
                break
        if not safeid:
            return {
                "solver_name": self.name,
                "solver_ok": False,
                "allow_replay": False,
                "cookies_to_set": {},
                "site_state_updates": {},
                "extra_headers": {},
                "max_replay": 0,
                "solver_failure_reason": "safeid_not_found",
            }
        return {
            "solver_name": self.name,
            "solver_ok": True,
            "allow_replay": True,
            "cookies_to_set": {"_safe": safeid},
            "site_state_updates": {"safeid": safeid},
            "extra_headers": {},
            "max_replay": 1,
        }
