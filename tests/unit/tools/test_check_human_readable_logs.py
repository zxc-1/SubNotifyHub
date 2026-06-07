from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_check_human_readable_logs_skips_worktree_directories(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    tool_dir = repo / "tools"
    tool_dir.mkdir(parents=True)
    source = Path("tools/check_human_readable_logs.py")
    checker = tool_dir / "check_human_readable_logs.py"
    checker.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

    worktree_file = repo / ".worktrees" / "old-branch" / "app" / "handler.py"
    worktree_file.parent.mkdir(parents=True)
    worktree_file.write_text("logger.detail('hidden in worktree', exc_info=True)\n", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(checker)],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
