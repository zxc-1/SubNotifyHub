from __future__ import annotations

import os
import subprocess
from pathlib import Path

import tools.check_local_only_paths as check_local_only_paths


def _write(path: Path, text: str = "x\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("GIT_"):
            env.pop(key)
    env.update(
        {
            "GIT_AUTHOR_NAME": "Test User",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test User",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
    )
    return env


def test_path_checker_blocks_local_runtime_data_docs_and_dotenv() -> None:
    offenders = check_local_only_paths.find_forbidden_paths(
        [
            "data/tg_bot.db",
            "docs/local-plan.md",
            ".env",
            ".env.local",
            ".env.example",
            "core/runtime_env.py",
        ]
    )

    assert offenders == ["data/tg_bot.db", "docs/local-plan.md", ".env", ".env.local"]


def test_main_scans_tracked_files_when_no_paths_are_passed(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, text=True, env=_git_env())
    _write(repo / "app.py")
    _write(repo / "data" / "forced.db")
    subprocess.run(["git", "add", "-f", "app.py", "data/forced.db"], cwd=repo, check=True, capture_output=True, text=True, env=_git_env())
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True, text=True, env=_git_env())
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(repo)

    assert check_local_only_paths.main([]) == 2
