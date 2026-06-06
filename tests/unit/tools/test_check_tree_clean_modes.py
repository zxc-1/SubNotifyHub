from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

import tools.check_tree_clean as check_tree_clean


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git_env(overrides: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    for name in check_tree_clean.GIT_LOCAL_ENV_VARS:
        env.pop(name, None)
    env.update(overrides or {})
    return env


def _make_repo(
    tmp_path: Path,
    *,
    tracked_files: dict[str, str],
    extra_dirs: list[str] | None = None,
) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, text=True, env=_git_env())
    for rel, text in tracked_files.items():
        _write(repo / rel, text)
    if tracked_files:
        subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True, text=True, env=_git_env())
        subprocess.run(
            ["git", "commit", "-m", "init"],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
            env=_git_env(
                {
                    "GIT_AUTHOR_NAME": "Test User",
                    "GIT_AUTHOR_EMAIL": "test@example.com",
                    "GIT_COMMITTER_NAME": "Test User",
                    "GIT_COMMITTER_EMAIL": "test@example.com",
                }
            ),
        )
    for rel in extra_dirs or []:
        (repo / rel).mkdir(parents=True, exist_ok=True)
    return repo


def test_release_surface_ignores_untracked_virtualenv(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, tracked_files={"app.py": "print('ok')\n"}, extra_dirs=[".venv/lib"])

    result = check_tree_clean.scan(repo, mode="release-surface")

    assert ".venv/" not in result.bad


def test_release_surface_ignores_inherited_git_hook_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_repo(tmp_path, tracked_files={"app.py": "print('ok')\n"}, extra_dirs=[".venv/lib"])
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "outer.git"))

    result = check_tree_clean.scan(repo, mode="release-surface")

    assert ".venv/" not in result.bad


def test_release_surface_flags_tracked_virtualenv_content(tmp_path: Path) -> None:
    repo = _make_repo(
        tmp_path,
        tracked_files={
            ".venv/lib/site.py": "tracked\n",
            "app.py": "print('ok')\n",
        },
    )

    result = check_tree_clean.scan(repo, mode="release-surface")

    assert ".venv/" in result.bad


def test_release_surface_flags_tracked_cache_directory_content(tmp_path: Path) -> None:
    repo = _make_repo(
        tmp_path,
        tracked_files={
            "__pycache__/app.pyc.keep": "tracked\n",
            "app.py": "print('ok')\n",
        },
    )

    result = check_tree_clean.scan(repo, mode="release-surface")

    assert "__pycache__/" in result.bad


def test_release_surface_flags_tracked_root_pnpm_lock_only(tmp_path: Path) -> None:
    repo = _make_repo(
        tmp_path,
        tracked_files={
            "pnpm-lock.yaml": "root lock\n",
            "frontend/pnpm-lock.yaml": "frontend lock\n",
            "app.py": "print('ok')\n",
        },
    )

    result = check_tree_clean.scan(repo, mode="release-surface")

    assert "pnpm-lock.yaml" in result.bad
    assert "frontend/pnpm-lock.yaml" not in result.bad


def test_worktree_hygiene_flags_virtualenv_and_caches(tmp_path: Path) -> None:
    repo = _make_repo(
        tmp_path,
        tracked_files={"app.py": "print('ok')\n"},
        extra_dirs=[".venv/lib", "__pycache__"],
    )

    result = check_tree_clean.scan(repo, mode="worktree-hygiene")

    assert ".venv/" in result.bad
    assert "__pycache__/" in result.bad


def test_transients_mode_flags_root_pnpm_lock_but_allows_frontend_lock(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, tracked_files={"app.py": "print('ok')\n"})
    _write(repo / "pnpm-lock.yaml", "root lock\n")
    _write(repo / "frontend" / "pnpm-lock.yaml", "frontend lock\n")

    result = check_tree_clean.scan(repo, mode="transients")

    assert "pnpm-lock.yaml" in result.bad
    assert "frontend/pnpm-lock.yaml" not in result.bad


def test_transients_mode_ignores_virtualenv_but_flags_caches(tmp_path: Path) -> None:
    repo = _make_repo(
        tmp_path,
        tracked_files={"app.py": "print('ok')\n"},
        extra_dirs=[".venv/lib", "__pycache__", ".pytest_cache"],
    )

    result = check_tree_clean.scan(repo, mode="transients")

    assert ".venv/" not in result.bad
    assert "__pycache__/" in result.bad
    assert ".pytest_cache/" in result.bad
