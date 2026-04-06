import os
import re
import sys
import warnings
from pathlib import Path

import pytest

from core.logging import get_biz_logger_adapter

logger = get_biz_logger_adapter(__name__)


def pytest_configure(config):  # type: ignore[override]
    config.addinivalue_line(
        "markers",
        "no_state_isolation: 跳过 tests.conftest 中依赖 settings.runtime 的全局状态隔离夹具",
    )


# 配置 hypothesis（可选：dev 依赖）
try:
    from hypothesis import HealthCheck
    from hypothesis import settings as hypothesis_settings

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
        file_path = str(collection_path).replace("\\", "/")
        if not file_path.endswith(".py"):
            return False
        if "/tests/" not in file_path:
            return False
        # Fast path: known property-test locations/patterns.
        if "/tests/property/" in file_path or file_path.endswith("_properties.py"):
            return True
        # General path: scan the file content for hypothesis imports.
        try:
            content = Path(file_path).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return False
        return ("from hypothesis " in content) or ("import hypothesis" in content)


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
    if request.node.get_closest_marker("no_state_isolation") is not None:
        yield
        return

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
        logger.debug("测试环境配置重载失败（已忽略） - 使用默认配置")

    yield


@pytest.fixture(autouse=True)
def _ci_log_gate(caplog):
    """CI 日志闸门（只在 CI_LOG_STRICT=1 时启用）。

    目标：把关键模块的 WARNING/ERROR 当作测试失败，避免“测试通过但一堆告警”。

    - 默认关闭（避免本地开发被噪音影响）。
    - CI 严格模式下：把“关键模块的异常/告警”升级为测试失败，防止线上才看到问题。
    """

    strict = os.getenv("CI_LOG_STRICT", "").lower() in {"1", "true", "yes", "on"}
    if not strict:
        yield
        return

    caplog.set_level("WARNING")
    yield

    # 监控范围（按前缀匹配）。
    # 说明：
    # - safe_context：任何 WARNING/ERROR 都应当在 CI 阶段暴露（strict 模式下会 re-raise）。
    # - share_resolver：允许“需要人工选择”（这是策略提示），但不允许隐藏异常。
    # - cloud115：允许 ed2k 规范化汇总（可见但不刷屏），不允许异常。
    # - tg_router：不允许异常；如确有预期告警，需显式加入 allow 规则。
    watch_prefixes = (
        "core.exceptions.safe_context",
        "application.usecases.share_resolver",
        "integrations.cloud115",
        "tg_bot.app.router",
    )

    # 允许的少数日志（避免误伤；确实需要才加，并写清原因/对应 issue）。
    # 规则：[(prefix, regex_on_enriched_text)]
    allow: list[tuple[str, str]] = [
        # share_resolver：策略提示，非异常
        ("application.usecases.share_resolver", r"需要人工选择"),
        # cloud115：ed2k 规范化汇总（去重后汇总，仍可见）
        ("integrations.cloud115", r"event=cloud115_ed2k_norm_summary"),
    ]

    def _enrich_msg(rec) -> str:
        # caplog 的 getMessage() 只包含 message；把常见 extra 字段补进去，便于 allow 匹配。
        msg = str(rec.getMessage())
        ev = getattr(rec, "event", None)
        if ev:
            msg += f" event={ev}"
        err_id = getattr(rec, "error_id", None)
        if err_id:
            msg += f" error_id={err_id}"
        return msg

    def _allowed(name: str, msg: str) -> bool:
        for pfx, pat in allow:
            if name.startswith(pfx) and re.search(pat, msg):
                return True
        return False

    bad = []
    for rec in caplog.records:
        if rec.levelname not in {"WARNING", "ERROR", "CRITICAL"}:
            continue
        if not rec.name.startswith(watch_prefixes):
            continue
        msg = _enrich_msg(rec)
        if _allowed(rec.name, msg):
            continue
        bad.append((rec.levelname, rec.name, msg))

    if bad:
        lines = [f"{lv} {name}: {msg[:220]}" for lv, name, msg in bad[:10]]
        raise AssertionError("❌ CI 日志闸门触发：出现未预期的 WARNING/ERROR 日志\n" + "\n".join(lines))
