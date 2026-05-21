from __future__ import annotations

import pytest

from web_access.challenge_solvers.sehuatang_safeid import SehuatangSafeidSolver


@pytest.mark.asyncio
async def test_sehuatang_safeid_solver_extracts_safeid_and_requests_http_replay() -> None:
    solver = SehuatangSafeidSolver()
    html = "<html><body><script>var safeid='safe-123';</script></body></html>"

    result = await solver.solve(
        {
            "source": "sehuatang",
            "purpose": "detail",
            "html": html,
            "status": 200,
            "headers": {},
            "final_url": "https://sehuatang.org/thread-1-1-1.html",
        }
    )

    assert result["solver_ok"] is True
    assert result["allow_replay"] is True
    assert result["cookies_to_set"] == {"_safe": "safe-123"}
    assert result["site_state_updates"] == {"safeid": "safe-123"}
    assert result["max_replay"] == 1
