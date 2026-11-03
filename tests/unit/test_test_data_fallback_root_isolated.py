from __future__ import annotations

from pathlib import Path

from core.runtime_env import get_data_fallback_root

# 本机从仓库跑开发后端时 /data 不可写，数据都落在这里（DATA_FALLBACK_ROOT 的默认值）。
_DEV_DATA_ROOT = Path("/tmp/emby_notifier_data").resolve()


def test_tests_do_not_use_the_dev_data_root() -> None:
    """测试不能把数据写进开发后端在用的目录：曾经每跑一次测试，就往开发环境写一份假的
    去重调度状态（scan-task-1、「上次运行成功」）和一条假的重复组（Movie / tmdb-1）。"""
    root = get_data_fallback_root().resolve()

    assert root != _DEV_DATA_ROOT
    assert not root.is_relative_to(_DEV_DATA_ROOT)


def test_dedup_default_config_lands_outside_the_dev_data_root() -> None:
    """全局去重调度器不传路径时用默认 ConfigStore，路径经 DATA_FALLBACK_ROOT 兜底。"""
    from services.dedup.stores.config_store import get_default_config_path

    assert not get_default_config_path().resolve().is_relative_to(_DEV_DATA_ROOT)
