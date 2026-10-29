from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path

import pytest
from uvicorn.config import Config
from uvicorn.main import main as uvicorn_cli
from uvicorn.supervisors.watchfilesreload import FileFilter

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _scripts() -> dict[str, str]:
    package = json.loads((PROJECT_ROOT / "package.json").read_text(encoding="utf-8"))
    return package["scripts"]


def test_local_start_scripts_export_strm_root_for_dev_resolver() -> None:
    scripts = _scripts()

    for script_name in ("start", "start:dev"):
        script = scripts[script_name]
        assert "DEDUP_STRM_ROOTS=${DEDUP_STRM_ROOTS:-${MEDIA_DIR:-$HOME/Desktop/emby-orbstack/strm}}" in script
        assert script.index("DEDUP_STRM_ROOTS=") < script.index("uvicorn app:app")


def _dev_script_uvicorn_args(project: Path) -> list[str]:
    """按 npm 的方式（sh -c）在 project 里执行 start:dev，用假 python 记下 uvicorn 收到的参数。"""
    args_file = project / "uvicorn.args"
    fake_python = project / ".venv" / "bin" / "python3.12"
    fake_python.parent.mkdir(parents=True)
    fake_python.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > {shlex.quote(str(args_file))}\n", encoding="utf-8")
    fake_python.chmod(0o755)
    subprocess.run(["sh", "-c", _scripts()["start:dev"]], cwd=project, check=True, timeout=30)
    args = args_file.read_text(encoding="utf-8").splitlines()
    assert args[:2] == ["-m", "uvicorn"]
    return args[2:]


def test_dev_reload_ignores_worktrees_inside_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 其他会话在仓库内的 .worktrees/、.claude/worktrees/ 里改文件，不能让开发后端跟着重启。
    project = tmp_path.resolve()
    args = _dev_script_uvicorn_args(project)
    monkeypatch.chdir(project)
    params = uvicorn_cli.make_context("uvicorn", args).params
    config = Config(
        app=params["app"],
        reload=params["reload"],
        reload_dirs=params["reload_dirs"] or None,
        reload_includes=params["reload_includes"] or None,
        reload_excludes=params["reload_excludes"] or None,
    )
    watch_filter = FileFilter(config)

    assert config.reload_dirs == [project]
    assert watch_filter(project / "app.py")
    assert watch_filter(project / "services" / "crawler" / "dashboard_service.py")
    assert not watch_filter(project / ".worktrees" / "feature" / "services" / "crawler" / "dashboard_service.py")
    assert not watch_filter(project / ".claude" / "worktrees" / "feature" / "core" / "app_context.py")
