from __future__ import annotations

from typing import Any

from web_access.challenge_solvers.noop import NoopChallengeSolver


class ChallengeEngine:
    def __init__(self, *, solvers=None) -> None:  # type: ignore[no-untyped-def]
        self.solvers = dict(solvers or {})
        self._noop = NoopChallengeSolver()

    async def apply_solver(self, **ctx):  # type: ignore[no-untyped-def]
        challenge_kind = str(ctx.get("challenge_kind") or "").strip()
        solver = self.solvers.get(challenge_kind) or self._noop
        result = dict(await solver.solve(dict(ctx)))
        result.setdefault("challenge_kind", challenge_kind or None)
        result.setdefault("solver_name", getattr(solver, "name", "unknown"))
        result.setdefault("solver_ok", False)
        result.setdefault("allow_replay", False)
        result.setdefault("cookies_to_set", {})
        result.setdefault("site_state_updates", {})
        result.setdefault("extra_headers", {})
        result.setdefault("max_replay", 0)
        result.setdefault("solver_replay_count", 0)
        self._merge_session_updates(ctx.get("session_state"), result)
        return result

    @staticmethod
    def _merge_session_updates(session_state: Any, result: dict[str, Any]) -> None:
        if not isinstance(session_state, dict):
            return
        cookies_to_set = {str(k): str(v) for k, v in dict(result.get("cookies_to_set") or {}).items() if str(k).strip()}
        site_state_updates = dict(result.get("site_state_updates") or {})
        if cookies_to_set:
            cookie_jar = session_state.setdefault("cookie_jar", {})
            if isinstance(cookie_jar, dict):
                cookie_jar.update(cookies_to_set)
        if site_state_updates:
            site_state = session_state.setdefault("site_state", {})
            if isinstance(site_state, dict):
                site_state.update(site_state_updates)
        trace = session_state.setdefault("solver_trace", [])
        if isinstance(trace, list):
            trace.append(
                {
                    "challenge_kind": result.get("challenge_kind"),
                    "solver_name": result.get("solver_name"),
                    "solver_ok": result.get("solver_ok"),
                    "allow_replay": result.get("allow_replay"),
                    "solver_replay_count": int(result.get("solver_replay_count") or 0),
                    "solver_failure_reason": result.get("solver_failure_reason"),
                }
            )
