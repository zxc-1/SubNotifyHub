from __future__ import annotations

import json
import subprocess
import sys

from domain.tmdb_match.autopick_rules import SHARE_FLOW_BLOCK_RULE_MATRIX, SHARE_FLOW_HOTSPOT_CHECKLIST


def test_tmdb_hotspot_scorecard_cli_matches_rule_matrix_truth_source() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.hotspot_scorecard",
            "emit",
            "tmdb_autopick_share_flow",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)

    assert payload == {
        **SHARE_FLOW_HOTSPOT_CHECKLIST,
        "rules": list(SHARE_FLOW_BLOCK_RULE_MATRIX),
    }
