from __future__ import annotations

from web_access.challenge_solvers.cloudflare_js import CloudflareJsSolver
from web_access.challenge_solvers.noop import NoopChallengeSolver
from web_access.challenge_solvers.sehuatang_safeid import SehuatangSafeidSolver


def default_challenge_solvers() -> dict[str, object]:
    return {
        "safe_gate": SehuatangSafeidSolver(),
        "cf_js_challenge": CloudflareJsSolver(),
    }


__all__ = ["CloudflareJsSolver", "NoopChallengeSolver", "SehuatangSafeidSolver", "default_challenge_solvers"]
