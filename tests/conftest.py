import logging
from core.logging import get_biz_logger_adapter
logger = get_biz_logger_adapter(__name__)

import os
import sys
import warnings
import pathlib
from pathlib import Path

import pytest

# 配置 hypothesis（可选：dev 依赖）
try:
    from hypothesis import settings as hypothesis_settings, HealthCheck

    hypothesis_settings.register_profile(
        "default",
        suppress_health_check=[HealthCheck.function_scoped_fixture],
    )
    hypothesis_settings.load_profile("default")
except ModuleNotFoundError:
    # CI/生产镜像可能不包含 hypothesis；此时跳过相关属性测试即可。
    pass

# If hypothesis is not installed, skip collecting property-based tests that import it at module import time.
def pytest_ignore_collect(collection_path: Path, config):  # type: ignore[override]
    """Skip hypothesis-based tests when hypothesis isn't installed.

    Many tests import hypothesis at module scope. When hypothesis is absent (common in
    minimal CI/prod images), pytest would fail during collection. We detect this and
    skip those files proactively.
    """
    try:
        import hypothesis  # noqa: F401
        return False
    except ModuleNotFoundError:
        file_path = str(collection_path).replace('\\', '/')
        if not file_path.endswith('.py'):
            return False
        if '/tests/' not in file_path:
            return False
        # Fast path: known property-test locations/patterns.
        if '/tests/property/' in file_path or file_path.endswith('_properties.py'):
            return True
        # General path: scan the file content for hypothesis imports.
        try:
            content = Path(file_path).read_text(encoding='utf-8', errors='ignore')
        except Exception:
            return False
        return ('from hypothesis ' in content) or ('import hypothesis' in content)



# Ensure project root is importable when running tests from repo dir.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Make config deterministic for tests.
os.environ.setdefault("LOG_LEVEL", "WARNING")

# Reduce noisy RuntimeWarning from psutil / ddtrace in constrained CI containers.
warnings.filterwarnings(
    "ignore",
    message=r".*swap memory stats couldn't be determined.*",
    category=RuntimeWarning,
)



@pytest.fixture(autouse=True)
def _isolate_state(request):
    # 跳过 hypothesis 属性测试，避免与 function-scoped fixture 冲突
    if "test_db_pool_properties" in request.fspath.basename:
        yield
        return
    if "test_frontend_common_properties" in request.fspath.basename:
        yield
        return
    
    # 动态获取 tmp_path 和 monkeypatch fixtures
    tmp_path = request.getfixturevalue("tmp_path")
    monkeypatch = request.getfixturevalue("monkeypatch")
    monkeypatch.setenv("RECENT_STORE_PATH", str(tmp_path / "recent_store.json"))
    monkeypatch.setenv("POSTER_CACHE_DIR", str(tmp_path / "poster_cache"))
    monkeypatch.setenv("ENV_PATH", str(tmp_path / ".env"))
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PATH", str(tmp_path / ".admin_session_secret"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.txt"))

    # Ensure settings singleton picks up the patched env.
    try:
        from settings.runtime import reload_settings
        reload_settings()
    except (ImportError, AttributeError, RuntimeError):
        logger.debug(f"测试环境配置重载失败（已忽略） - 使用默认配置")

    yield
