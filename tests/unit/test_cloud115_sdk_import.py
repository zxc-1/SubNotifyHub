from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_p115client_imports_from_repository_root() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-c", "from p115client import P115Client, check_response"],
        cwd=repository_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
