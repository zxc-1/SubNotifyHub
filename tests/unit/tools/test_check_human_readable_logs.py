from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest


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


def _run_checker(repo: Path) -> subprocess.CompletedProcess[str]:
    checker = repo / "tools" / "check_human_readable_logs.py"
    checker.parent.mkdir(parents=True, exist_ok=True)
    checker.write_text(Path("tools/check_human_readable_logs.py").read_text(encoding="utf-8"), encoding="utf-8")
    return subprocess.run([sys.executable, str(checker)], cwd=repo, text=True, capture_output=True, check=False)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("parent", [(".worktrees", "feature"), ("venv", "repo"), ("tools", "repo"), ("tests", "repo"), ("core", "logging")])
def test_directories_above_the_repo_do_not_decide_what_gets_scanned(tmp_path: Path, parent: tuple[str, str]) -> None:
    # 仓库放在 .worktrees/ 下时以前全部文件都被跳过：本地什么都查不出来，到 CI 才失败
    repo = tmp_path.joinpath(*parent)
    _write(repo / "app" / "handler.py", "logger.detail('boom', exc_info=True)\n")

    result = _run_checker(repo)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "handler.py" in result.stdout


@pytest.mark.parametrize("parent", [(".worktrees", "feature"), ("tools", "repo"), ("tests", "repo")])
def test_humanize_reference_is_found_whatever_directory_the_repo_sits_in(tmp_path: Path, parent: tuple[str, str]) -> None:
    repo = tmp_path.joinpath(*parent)
    _write(repo / "app" / "handler.py", "humanize_message('x')\n")

    result = _run_checker(repo)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "humanize converter reference" in result.stdout


@pytest.mark.parametrize("rel_path", ["tools/helper.py", "tests/helper.py", "core/logging/helper.py"])
def test_detail_exc_info_is_allowed_in_the_same_places_inside_the_repo(tmp_path: Path, rel_path: str) -> None:
    repo = tmp_path / "repo"
    _write(repo / rel_path, "logger.detail('boom', exc_info=True)\n")

    result = _run_checker(repo)

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("rel_path", ["tools/helper.py", "tests/helper.py"])
def test_humanize_reference_is_allowed_in_tooling_and_tests_inside_the_repo(tmp_path: Path, rel_path: str) -> None:
    repo = tmp_path / "repo"
    _write(repo / rel_path, "humanize_message('x')\n")

    result = _run_checker(repo)

    assert result.returncode == 0, result.stdout + result.stderr


def test_core_outside_logging_is_still_checked(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write(repo / "core" / "db" / "helper.py", "logger.detail('boom', exc_info=True)\n")

    result = _run_checker(repo)

    assert result.returncode == 2, result.stdout + result.stderr
