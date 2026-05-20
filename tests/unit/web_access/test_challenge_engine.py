from __future__ import annotations

import pytest

from web_access.challenge_engine import ChallengeEngine


class _FakeSolver:
    name = "fake"

    async def solve(self, ctx):  # type: ignore[no-untyped-def]
        return {
            "solver_ok": True,
            "allow_replay": True,
            "cookies_to_set": {"solver_cookie": "token-1"},
            "site_state_updates": {"challenge_passed": True},
            "extra_headers": {},
            "max_replay": 1,
            "solver_replay_count": 1,
        }


@pytest.mark.asyncio
async def test_challenge_engine_merges_solver_updates_into_session_state() -> None:
    engine = ChallengeEngine(solvers={"cf_js_challenge": _FakeSolver()})
    session_state = {"cookie_jar": {"sid": "old"}, "site_state": {}}

    result = await engine.apply_solver(
        challenge_kind="cf_js_challenge",
        source="x1080x",
        purpose="list",
        html="<html>challenge</html>",
        status=403,
        headers={"cf-mitigated": "challenge"},
        final_url="https://agaghhh.cc/forum.php",
        session_state=session_state,
    )

    assert result["solver_name"] == "fake"
    assert result["challenge_kind"] == "cf_js_challenge"
    assert result["allow_replay"] is True
    assert result["solver_replay_count"] == 1
    assert session_state["cookie_jar"]["solver_cookie"] == "token-1"
    assert session_state["site_state"]["challenge_passed"] is True
    assert session_state["solver_trace"] == [
        {
            "challenge_kind": "cf_js_challenge",
            "solver_name": "fake",
            "solver_ok": True,
            "allow_replay": True,
            "solver_replay_count": 1,
            "solver_failure_reason": None,
        }
    ]
