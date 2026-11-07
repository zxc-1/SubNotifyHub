from __future__ import annotations

from pathlib import Path

import pytest

import tools.check_asyncio_globals as check_asyncio_globals


def _write(path: Path, text: str = "VALUE = 1\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("parent", [(".worktrees", "feature"), ("tests", "repo"), ("tools", "repo")])
def test_directories_above_the_scan_root_do_not_hide_its_files(tmp_path: Path, parent: tuple[str, str]) -> None:
    # 仓库放在 .worktrees/ 下时以前一个文件都扫不到，这项检查在工作树里等于没跑
    scan_root = tmp_path.joinpath(*parent, "core")
    kept = _write(scan_root / "nested" / "kept.py")

    assert check_asyncio_globals.iter_py_files(scan_root, exclude_dirs={"tests", "tools"}) == [kept]


def test_hidden_and_excluded_directories_inside_the_scan_root_stay_skipped(tmp_path: Path) -> None:
    scan_root = tmp_path / "core"
    kept = _write(scan_root / "kept.py")
    _write(scan_root / ".cache" / "hidden.py")
    _write(scan_root / "tests" / "excluded.py")

    assert check_asyncio_globals.iter_py_files(scan_root, exclude_dirs={"tests"}) == [kept]


def test_main_reports_a_module_level_primitive_in_a_repo_under_worktrees(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    scan_root = tmp_path / ".worktrees" / "feature" / "core"
    _write(scan_root / "broken.py", "import asyncio\n\nLOCK = asyncio.Lock()\n")

    rc = check_asyncio_globals.main(["--paths", str(scan_root)])

    assert rc == 2
    assert "broken.py" in capsys.readouterr().out
