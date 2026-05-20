from __future__ import annotations


class NoopChallengeSolver:
    name = "noop"

    async def solve(self, ctx):  # type: ignore[no-untyped-def]
        del ctx
        return {
            "solver_name": self.name,
            "solver_ok": False,
            "allow_replay": False,
            "cookies_to_set": {},
            "site_state_updates": {},
            "extra_headers": {},
            "max_replay": 0,
            "solver_failure_reason": "noop",
        }
