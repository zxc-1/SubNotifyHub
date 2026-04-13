from __future__ import annotations

import subprocess
from pathlib import Path

import tools.check_tree_clean as check_tree_clean


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _make_repo(
    tmp_path: Path,
    *,
    tracked_files: dict[str, str],
    extra_dirs: list[str] | None = None,
) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, text=True)
    for rel, text in tracked_files.items():
        _write(repo / rel, text)
    if tracked_files:
        subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True, text=True)
        subprocess.run(
            ["git", "commit", "-m", "init"],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
            env={
                "GIT_AUTHOR_NAME": "Test User",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test User",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            },
        )
    for rel in extra_dirs or []:
        (repo / rel).mkdir(parents=True, exist_ok=True)
    return repo


def test_release_surface_ignores_untracked_virtualenv(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, tracked_files={"app.py": "print('ok')\n"}, extra_dirs=[".venv/lib"])

    result = check_tree_clean.scan(repo, mode="release-surface")

    assert ".venv/" not in result.bad


def test_worktree_hygiene_flags_virtualenv_and_caches(tmp_path: Path) -> None:
    repo = _make_repo(
        tmp_path,
        tracked_files={"app.py": "print('ok')\n"},
        extra_dirs=[".venv/lib", "__pycache__"],
    )

    result = check_tree_clean.scan(repo, mode="worktree-hygiene")

    assert ".venv/" in result.bad
    assert "__pycache__/" in result.bad
