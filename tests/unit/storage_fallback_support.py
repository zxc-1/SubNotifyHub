"""存储兜底相关测试共用的假写权限 / 运行形态（开发 vs 容器）。真实 /data 一律碰不到。"""

from __future__ import annotations

from pathlib import Path

import pytest

from bootstrap import bootstrap_preflight as preflight_mod
from core import data_paths as data_paths_mod
from core import preflight_helpers
from core import runtime_env as runtime_env_mod
from tools import cli as cli_mod

DATA_ROOT = Path("/data")


def _under(path: Path, roots: tuple[Path, ...]) -> bool:
    return any(path.is_relative_to(root) for root in roots)


def install_writability(monkeypatch: pytest.MonkeyPatch, *, blocked: tuple[Path, ...], writable: tuple[Path, ...] = ()) -> None:
    """写权限探测换成假的：blocked 下不可写，writable 下可写，其余（都在 tmp_path 里）走真实探测。"""

    def fake(path: Path, *, is_dir: bool = False) -> bool:
        target = Path(path) if is_dir else Path(path).parent
        if _under(target, blocked):
            return False
        if _under(target, writable):
            return True
        return preflight_helpers.path_writable(Path(path), is_dir=is_dir)

    for module in (preflight_mod, cli_mod, data_paths_mod):
        monkeypatch.setattr(module, "path_writable", fake)
    monkeypatch.setattr(runtime_env_mod, "_path_writable", fake)


def set_repo_runtime(monkeypatch: pytest.MonkeyPatch, *, from_repo: bool) -> None:
    """from_repo=True 模拟从仓库跑（开发环境），False 模拟容器。"""
    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.setattr(runtime_env_mod, "_running_from_project_repo", lambda: from_repo)
    monkeypatch.setattr(runtime_env_mod, "_project_repo_root", lambda: repo_root)
    for module in (data_paths_mod, preflight_mod, cli_mod):
        monkeypatch.setattr(module, "running_from_project_repo", lambda: from_repo, raising=False)
        monkeypatch.setattr(module, "project_repo_root", lambda: repo_root, raising=False)
