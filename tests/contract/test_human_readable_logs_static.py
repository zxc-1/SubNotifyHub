"""Contract: human-readable-logs static checks.

Validates:
- No heuristic log converters remain (humanize_message / core.logging.humanize).
- No call-site uses `.detail(..., exc_info=True)` outside core/logging.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_human_readable_logs_static_checks() -> None:
    root = Path(__file__).resolve().parents[2]
    script = root / "tools" / "check_human_readable_logs.py"
    assert script.exists(), f"missing checker: {script}"
    proc = subprocess.run([sys.executable, str(script)], cwd=str(root), capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
