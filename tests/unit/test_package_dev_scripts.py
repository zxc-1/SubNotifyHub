from __future__ import annotations

import json
import os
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


_LOCAL_START_SCRIPTS = ("start", "start:dev")


def _run_script(
    project: Path,
    script_name: str = "start:dev",
    *,
    home: Path | None = None,
    env_overrides: dict[str, str] | None = None,
) -> tuple[list[str], dict[str, str]]:
    """按 npm 的方式（sh -c）在 project 里执行本地启动脚本，用假 python 记下 uvicorn 收到的参数和环境变量。

    start 先跑 npm run build:frontend，这里用假 npm 跳过；HOME 一律指到临时目录，
    脚本建的默认数据目录不会落到真实家目录里。
    """
    args_file = project / "uvicorn.args"
    env_file = project / "uvicorn.env"
    fake_bin = project / "fake-bin"
    fake_bin.mkdir()
    (fake_bin / "npm").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "npm").chmod(0o755)
    fake_python = project / ".venv" / "bin" / "python3.12"
    fake_python.parent.mkdir(parents=True)
    fake_python.write_text(
        f"#!/bin/sh\nprintf '%s\\n' \"$@\" > {shlex.quote(str(args_file))}\n"
        f'printf \'DATA_FALLBACK_ROOT=%s\\nDEDUP_STRM_ROOTS=%s\\n\' "$DATA_FALLBACK_ROOT" "$DEDUP_STRM_ROOTS" > {shlex.quote(str(env_file))}\n',
        encoding="utf-8",
    )
    fake_python.chmod(0o755)
    env = {key: value for key, value in os.environ.items() if key not in {"DATA_FALLBACK_ROOT", "DEDUP_STRM_ROOTS", "MEDIA_DIR"}}
    env["HOME"] = str(home or project / "home")
    env["PATH"] = f"{fake_bin}{os.pathsep}{env.get('PATH', '')}"
    env.update(env_overrides or {})
    subprocess.run(["sh", "-c", _scripts()[script_name]], cwd=project, env=env, check=True, timeout=30)
    args = args_file.read_text(encoding="utf-8").splitlines()
    assert args[:2] == ["-m", "uvicorn"]
    seen = dict(line.split("=", 1) for line in env_file.read_text(encoding="utf-8").splitlines())
    return args[2:], seen


def _run_dev_script(project: Path, *, home: Path | None = None, data_root: str | None = None) -> tuple[list[str], str]:
    args, seen = _run_script(project, home=home, env_overrides={"DATA_FALLBACK_ROOT": data_root} if data_root is not None else None)
    return args, seen["DATA_FALLBACK_ROOT"]


def _dev_script_uvicorn_args(project: Path) -> list[str]:
    return _run_dev_script(project)[0]


@pytest.mark.parametrize("script_name", _LOCAL_START_SCRIPTS)
@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, "{home}/Desktop/emby-orbstack/strm"),
        ({"MEDIA_DIR": "/media/strm"}, "/media/strm"),
        ({"MEDIA_DIR": "/media/strm", "DEDUP_STRM_ROOTS": "/explicit/strm"}, "/explicit/strm"),
    ],
)
def test_local_start_scripts_export_strm_root_for_dev_resolver(tmp_path: Path, script_name: str, overrides: dict[str, str], expected: str) -> None:
    home = tmp_path / "home"
    _, seen = _run_script(tmp_path.resolve(), script_name, home=home, env_overrides=overrides)

    assert seen["DEDUP_STRM_ROOTS"] == expected.format(home=home)


@pytest.mark.parametrize("script_name", _LOCAL_START_SCRIPTS)
def test_local_start_scripts_default_to_persistent_data_root(tmp_path: Path, script_name: str) -> None:
    # 默认的 /tmp/emby_notifier_data 会被系统清掉（11-01 丢过一次开发库和 .env），本地启动要落到家目录。
    home = tmp_path / "home"
    _, seen = _run_script(tmp_path.resolve(), script_name, home=home)

    assert seen["DATA_FALLBACK_ROOT"] == f"{home}/.subnotifyhub/dev-data"
    assert (home / ".subnotifyhub" / "dev-data").is_dir()


@pytest.mark.parametrize("script_name", _LOCAL_START_SCRIPTS)
def test_local_start_scripts_keep_explicit_data_root(tmp_path: Path, script_name: str) -> None:
    explicit = tmp_path / "explicit-root"
    _, seen = _run_script(tmp_path.resolve(), script_name, env_overrides={"DATA_FALLBACK_ROOT": str(explicit)})

    assert seen["DATA_FALLBACK_ROOT"] == str(explicit)
    assert not (tmp_path / "home" / ".subnotifyhub").exists()


def test_start_script_default_matches_code_default_when_running_from_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 脚本里写死的默认目录和 core.runtime_env 的默认值（从仓库跑、没设 DATA_FALLBACK_ROOT）必须是同一个，
    # 否则手动起 uvicorn、tools/cli.py、scripts/* 和 npm 起的开发后端各用各的数据
    from core import runtime_env

    home = tmp_path / "home"
    _, script_root = _run_dev_script(tmp_path.resolve(), home=home)
    monkeypatch.setattr(runtime_env, "_running_from_project_repo", lambda: True)
    monkeypatch.delenv("DATA_FALLBACK_ROOT", raising=False)
    monkeypatch.setenv("HOME", str(home))

    assert runtime_env.get_data_fallback_root() == Path(script_root)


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
