from __future__ import annotations

from pathlib import Path

import pytest

import tools.scan_swallowed_exceptions as scan_swallowed_exceptions


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_changed_only_gate_blocks_silent_pass_in_changed_files(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    target = tmp_path / "services" / "broken.py"
    _write(
        target,
        """
def run() -> None:
    try:
        risky()
    except Exception:
        pass
""".lstrip(),
    )

    monkeypatch.setattr(scan_swallowed_exceptions, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(
        scan_swallowed_exceptions,
        "_changed_python_files",
        lambda root: [target.resolve()],
    )

    rc = scan_swallowed_exceptions.main(["--changed-only", "--summary"])
    out = capsys.readouterr().out

    assert rc == 1
    assert "扫描范围: changed files" in out
    assert "阻塞问题: 1" in out
    assert "except Exception: pass" in out


def test_changed_only_gate_reports_logger_only_but_does_not_block(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    target = tmp_path / "services" / "warn_only.py"
    _write(
        target,
        """
def run(logger) -> None:
    try:
        risky()
    except Exception:
        logger.exception("boom")
""".lstrip(),
    )

    monkeypatch.setattr(scan_swallowed_exceptions, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(
        scan_swallowed_exceptions,
        "_changed_python_files",
        lambda root: [target.resolve()],
    )

    rc = scan_swallowed_exceptions.main(["--changed-only", "--summary"])
    out = capsys.readouterr().out

    assert rc == 0
    assert "扫描范围: changed files" in out
    assert "阻塞问题: 0" in out
    assert "仅记录问题: 1" in out
    assert "logger.exception only" in out


def test_paths_mode_reports_explicit_paths_scope(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    target = tmp_path / "services" / "clean.py"
    _write(
        target,
        """
def run() -> None:
    return None
""".lstrip(),
    )

    monkeypatch.setattr(scan_swallowed_exceptions, "REPO_ROOT", tmp_path)

    rc = scan_swallowed_exceptions.main(["--paths", str(target), "--summary"])
    out = capsys.readouterr().out

    assert rc == 0
    assert "扫描范围: explicit paths" in out
    assert "总计发现: 0 处静默异常" in out


@pytest.mark.parametrize("parent", [(".worktrees", "feature"), ("venv", "repo")])
def test_directory_scan_finds_files_whatever_directory_the_repo_sits_in(tmp_path, monkeypatch, capsys, parent) -> None:
    # 仓库放在 .worktrees/ 下时以前目录扫描一个文件都扫不到，报「0 个问题」看着像通过
    repo = tmp_path.joinpath(*parent)
    _write(
        repo / "core" / "broken.py",
        """
def run() -> None:
    try:
        risky()
    except Exception:
        pass
""".lstrip(),
    )
    monkeypatch.setattr(scan_swallowed_exceptions, "REPO_ROOT", repo)

    rc = scan_swallowed_exceptions.main(["--paths", "core", "--summary"])
    out = capsys.readouterr().out

    assert rc == 1
    assert "阻塞问题: 1" in out


def test_directory_scan_still_skips_hidden_and_excluded_directories_inside_it(tmp_path) -> None:
    scan_dir = tmp_path / "core"
    kept = scan_dir / "kept.py"
    _write(kept, "VALUE = 1\n")
    _write(scan_dir / ".cache" / "hidden.py", "VALUE = 1\n")
    _write(scan_dir / "node_modules" / "vendored.py", "VALUE = 1\n")

    found = list(scan_swallowed_exceptions.iter_py_files(tmp_path, [scan_dir], {"node_modules"}))

    assert found == [kept]
