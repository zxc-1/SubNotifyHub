from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PROJECT_ROOT / "scripts" / "ensure_worktree_venv.sh"


def _git_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
        env.pop(name, None)
    env.update(extra or {})
    return env


def _run(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, env=env or _git_env(), check=True, capture_output=True, text=True)


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _run(["git", "init"], cwd=repo)
    (repo / "README.md").write_text("demo\n", encoding="utf-8")
    (repo / ".gitignore").write_text(".venv/\n", encoding="utf-8")
    _run(["git", "add", "README.md", ".gitignore"], cwd=repo)
    _run(
        ["git", "commit", "-m", "init"],
        cwd=repo,
        env=_git_env(
            {
                "GIT_AUTHOR_NAME": "Test User",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test User",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }
        ),
    )
    return repo


def _add_worktree(repo: Path, tmp_path: Path) -> Path:
    worktree = tmp_path / "wt"
    _run(["git", "worktree", "add", "-b", "feature/test", str(worktree), "HEAD"], cwd=repo)
    return worktree


def _write_executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def test_ensure_worktree_venv_links_shared_virtualenv(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _write_executable(repo / ".venv" / "bin" / "python3.12", "#!/usr/bin/env bash\nexit 0\n")
    worktree = _add_worktree(repo, tmp_path)

    result = subprocess.run(["bash", str(SCRIPT)], cwd=worktree, env=_git_env(), capture_output=True, text=True)

    assert result.returncode == 0, result.stderr or result.stdout
    linked_bin = worktree / ".venv" / "bin"
    assert (worktree / ".venv").is_dir()
    assert linked_bin.is_symlink()
    assert linked_bin.resolve() == (repo / ".venv" / "bin").resolve()
    status = subprocess.run(
        ["git", "status", "--short", ".venv"],
        cwd=worktree,
        env=_git_env(),
        capture_output=True,
        text=True,
        check=True,
    )
    assert status.stdout == ""


def test_ensure_worktree_venv_fails_without_shared_virtualenv(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    worktree = _add_worktree(repo, tmp_path)

    result = subprocess.run(["bash", str(SCRIPT)], cwd=worktree, env=_git_env(), capture_output=True, text=True)

    assert result.returncode == 1
    assert "共享 .venv 不存在" in result.stderr
