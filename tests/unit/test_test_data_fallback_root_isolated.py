from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

from core.runtime_env import get_data_fallback_root

# tests/conftest.py 在导入项目模块之前，把 DATA_FALLBACK_ROOT 指到本进程自己的临时目录（前缀 snh-test-data-）。
# 这里断言用到的就是那个目录，而不是「不是某个开发目录」：开发后端的默认目录以后再改，这条也照样有效。
_TEST_ROOT_PREFIX = "snh-test-data-"


def _test_root() -> Path:
    return get_data_fallback_root().resolve()


def test_tests_write_into_their_own_temporary_data_root() -> None:
    """测试不能把数据写进开发后端在用的目录：曾经每跑一次测试，就往开发环境写一份假的
    去重调度状态（scan-task-1、「上次运行成功」）和一条假的重复组（Movie / tmdb-1）。"""
    root = _test_root()

    assert root.parent == Path(tempfile.gettempdir()).resolve()
    assert root.name.startswith(_TEST_ROOT_PREFIX)
    assert root.is_dir()


def test_dedup_default_config_lands_in_the_test_data_root() -> None:
    """全局去重调度器不传路径时用默认 ConfigStore，路径经 DATA_FALLBACK_ROOT 兜底。"""
    from services.dedup.stores.config_store import get_default_config_path

    assert get_default_config_path().resolve().is_relative_to(_test_root())


def test_browser_session_profiles_land_in_the_test_data_root() -> None:
    """浏览器会话目录默认在 /tmp/web_access_sessions，开发后端的真实登录态也在那里；
    cloakbrowser 等集成测试跑一次就在里面多建一个目录。"""
    from web_access.internal_stealth import session_profile_dir

    dev_root = Path("/tmp/web_access_sessions").resolve()
    backend = f"isolation-check-{uuid.uuid4().hex[:8]}"
    profile = Path(session_profile_dir("isolation-check", backend)).resolve()
    try:
        assert profile.is_relative_to(_test_root())
    finally:
        # 没隔离时目录会建在开发目录里：只删本测试刚建的那两层
        if profile.is_relative_to(dev_root):
            profile.rmdir()
            profile.parent.rmdir()
