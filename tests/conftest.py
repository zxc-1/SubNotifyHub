import asyncio
import atexit
import os
import re
import shutil
import sys
import tempfile
import warnings
from pathlib import Path

import pytest

# 从仓库跑时 /data 不可写，数据路径都兜底到 DATA_FALLBACK_ROOT，本机开发后端也用同一个默认目录。
# 测试没单独指定路径的（如全局去重调度器、扫描历史）会写进去，开发环境里就多出假的「上次扫描成功」
# 和重复组；浏览器会话目录（默认 /tmp/web_access_sessions）同理，开发后端的真实登录态也在那里。
# 每个测试进程改用自己的临时目录（外面已设的值也覆盖），退出时删掉；
# 要在导入项目模块之前设好，模块导入时算路径的也不会落到开发目录。
_TEST_DATA_FALLBACK_ROOT = tempfile.mkdtemp(prefix="snh-test-data-")
os.environ["DATA_FALLBACK_ROOT"] = _TEST_DATA_FALLBACK_ROOT
os.environ["WEB_ACCESS_SESSION_ROOT"] = os.path.join(_TEST_DATA_FALLBACK_ROOT, "web_access_sessions")
atexit.register(shutil.rmtree, _TEST_DATA_FALLBACK_ROOT, ignore_errors=True)

from core.logging import get_biz_logger_adapter  # noqa: E402

logger = get_biz_logger_adapter(__name__)


def pytest_configure(config):  # type: ignore[override]
    config.addinivalue_line(
        "markers",
        "no_state_isolation: 跳过 tests.conftest 中依赖 settings.runtime 的全局状态隔离夹具",
    )


def pytest_sessionfinish(session, exitstatus):  # type: ignore[override]
    del session, exitstatus
    try:
        from core.http import close_all_http_clients

        asyncio.run(close_all_http_clients())
    except Exception as exc:
        logger.warning("测试会话结束时关闭共享 HTTP 客户端失败：%s", type(exc).__name__)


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

    Return None (not False) when not skipping: pytest takes the first non-None result and
    conftest hooks run before pytest's own, so False would disable --ignore, collect_ignore
    and norecursedirs.
    """
    try:
        import hypothesis  # noqa: F401

        return None
    except ModuleNotFoundError:
        file_path = str(collection_path).replace("\\", "/")
        if not file_path.endswith(".py"):
            return None
        if "/tests/" not in file_path:
            return None
        # Fast path: known property-test locations/patterns.
        if "/tests/property/" in file_path or file_path.endswith("_properties.py"):
            return True
        # General path: scan the file content for hypothesis imports.
        try:
            content = Path(file_path).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return None
        if ("from hypothesis " in content) or ("import hypothesis" in content):
            return True
        return None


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
def _reset_data_fallback_registry():
    # 兜底登记表是进程级的：模拟容器的用例记下的兜底不能漏到同 worker 后面的用例（/health 告警会多出来）。
    from core.data_paths import reset_data_fallback_state

    reset_data_fallback_state()
    try:
        yield
    finally:
        reset_data_fallback_state()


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
    from ports.settings_provider import clear_settings_provider

    clear_settings_provider()
    monkeypatch.setenv("RECENT_STORE_PATH", str(tmp_path / "recent_store.json"))
    monkeypatch.setenv("POSTER_CACHE_DIR", str(tmp_path / "poster_cache"))
    monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))
    # 镜像偏好会落盘：每个用例从自己的 COVER_CACHE_DIR 重新读，不继承前一个用例的进程内状态
    mirrors = sys.modules.get("crawler.forum_image_mirrors")
    if mirrors is not None:
        monkeypatch.setattr(mirrors, "_preferred_hosts", None)
    # fake-IP 背后的真实地址按域名缓存在进程里：每个用例从空缓存开始，不吃前一个用例的假 DNS 应答
    host_guard = sys.modules.get("crawler.public_host_guard")
    if host_guard is not None:
        monkeypatch.setattr(host_guard, "_real_dns_cache", {})
    # 缓存淘汰的节流时间记在进程里：每个用例的第一次存取都会扫一次自己的 COVER_CACHE_DIR
    cover_cache = sys.modules.get("crawler.cover_cache")
    if cover_cache is not None:
        monkeypatch.setattr(cover_cache, "_last_evict", None)
    monkeypatch.setenv("ENV_PATH", str(tmp_path / ".env"))
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PATH", str(tmp_path / ".admin_session_secret"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.txt"))

    # xdist 隔离：清除可能被同 worker 前序测试泄漏的服务配置 env
    monkeypatch.delenv("EMBY_BASE_URL", raising=False)
    monkeypatch.delenv("EMBY_API_KEY", raising=False)
    # 开发机 shell 里设了这两个，测试会删改真实的密钥文件和旧 .env.local
    monkeypatch.delenv("ENV_SECRETS_KEY_FILE", raising=False)
    monkeypatch.delenv("ENV_LOCAL_PATH", raising=False)

    # Ensure settings singleton picks up the patched env.
    from settings.runtime import reload_settings

    reload_settings()

    try:
        yield
    finally:
        clear_settings_provider()


# 进程内的限流/冷却状态：TestClient 的来源 IP 都是 "testclient"，不清掉会让前一个测试的失败次数锁住后一个测试。
# 只清已导入的模块，没用到的测试不额外导入。
_PROCESS_GUARD_RESETS = (
    ("forward_bridge.login_guard", "reset_login_guard"),
    ("admin.routes_auth", "reset_admin_login_limiter"),
    ("core.webhook_security", "reset_proxy_header_hint"),
    ("tg_bot.app.unauthorized_notice", "reset_unauthorized_notice"),
    # 按钮「已处理」记录：前一个测试提交 / 取消过的 token（常用同一个 "tok"）会让后一个测试的过期分支变成「已处理」
    ("tg_bot.common.session_manager", "reset_handled_sessions"),
    ("tg_bot.features.share.callbacks", "reset_handled_choices"),
    ("tg_bot.features.cloud115.dedup", "reset_handled_prompts"),
)


def _reset_process_guards() -> None:
    for module_name, reset_name in _PROCESS_GUARD_RESETS:
        reset = getattr(sys.modules.get(module_name), reset_name, None)
        if callable(reset):
            reset()


@pytest.fixture(autouse=True)
def _reset_process_guard_state():
    _reset_process_guards()
    yield
    _reset_process_guards()


_CI_LOG_WATCH_PREFIXES = (
    "core.exceptions.safe_context",
    "application.usecases.share_resolver",
    "integrations.cloud115",
    "tg_bot.app.router",
)

# 允许的少数日志（避免误伤；确实需要才加，并写清原因/对应 issue）。
# 规则：[(prefix, regex_on_enriched_text)]
_CI_LOG_ALLOW_RULES: list[tuple[str, str]] = [
    # share_resolver：策略提示，非异常
    ("application.usecases.share_resolver", r"需要人工选择"),
    # cloud115：ed2k 规范化汇总（去重后汇总，仍可见）
    ("integrations.cloud115", r"event=cloud115_ed2k_norm_summary"),
]


def _ci_log_strict_enabled() -> bool:
    return os.getenv("CI_LOG_STRICT", "").lower() in {"1", "true", "yes", "on"}


def _ci_log_enriched_message(record) -> str:
    # caplog 的 getMessage() 只包含 message；把常见 extra 字段补进去，便于 allow 匹配。
    message = str(record.getMessage())
    for attr in ("event", "error_id"):
        value = getattr(record, attr, None)
        if value:
            message += f" {attr}={value}"
    return message


def _ci_log_allowed(name: str, message: str) -> bool:
    return any(name.startswith(prefix) and re.search(pattern, message) for prefix, pattern in _CI_LOG_ALLOW_RULES)


def _unexpected_ci_log_records(records):
    bad = []
    for record in records:
        if record.levelname not in {"WARNING", "ERROR", "CRITICAL"}:
            continue
        if not record.name.startswith(_CI_LOG_WATCH_PREFIXES):
            continue
        message = _ci_log_enriched_message(record)
        if not _ci_log_allowed(record.name, message):
            bad.append((record.levelname, record.name, message))
    return bad


@pytest.fixture(autouse=True)
def _ci_log_gate(caplog):
    """CI 日志闸门（只在 CI_LOG_STRICT=1 时启用）。

    目标：把关键模块的 WARNING/ERROR 当作测试失败，避免“测试通过但一堆告警”。

    - 默认关闭（避免本地开发被噪音影响）。
    - CI 严格模式下：把“关键模块的异常/告警”升级为测试失败，防止线上才看到问题。
    """

    if not _ci_log_strict_enabled():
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
    bad = _unexpected_ci_log_records(caplog.records)
    if bad:
        lines = [f"{level} {name}: {message[:220]}" for level, name, message in bad[:10]]
        raise AssertionError("❌ CI 日志闸门触发：出现未预期的 WARNING/ERROR 日志\n" + "\n".join(lines))
