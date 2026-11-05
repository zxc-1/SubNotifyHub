"""兜底登记表之外还漏着的几处存储兜底，以及兜底告警本身的几个毛病。

- NSFW 封面缓存默认 /app/data/cover_cache：容器里 /app 属 root、运行用户写不了，永远静默落进
  DATA_FALLBACK_ROOT（容器 /tmp），重建容器就丢。默认改到 /data 卷，写不了时走登记表。
- Blob 存储的最后一级兜底 /tmp/emby_notifier_blob_store 不进登记表，只打一条按 reason 节流的告警。
- 各存储自己的「不可写：已自动回退」提示：从仓库跑时强制本地兜底也打（开发环境每次重启 4 条假告警），
  容器里真兜底又和登记表各打一条。统一由登记表打，每个兜底一条。
- 设置校验器在 init_logging 之前就解析路径，那时打的告警走 logging.lastResort，路径字段全丢；
  登记表的告警要等日志初始化完再打。
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.data_paths import data_fallback_health_warnings, log_new_data_fallbacks, resolve_file_with_data_fallback
from core.logging import bizlog
from core.runtime_env import data_fallback_records
from settings.runtime import reload_settings, set_settings
from tests.unit.storage_fallback_support import DATA_ROOT, install_writability, set_repo_runtime


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch):
    # 各存储的旧提示用 warn_once 去重，键是进程级的；不清的话跑过别的用例就不打了，测不出来。
    monkeypatch.setattr(bizlog, "_WARN_ONCE_KEYS", set())
    for name in (
        "COVER_CACHE_DIR",
        "TG_BOT_DB_PATH",
        "TG_BOT_POLL_OFFSET_PATH",
        "WEBHOOK_OUTBOX_DB_PATH",
        "CRAWLER_DB_PATH",
        "CRAWLER_OVERRIDES_FILE",
        "ADMIN_INIT_PASSWORD_PATH",
    ):
        monkeypatch.delenv(name, raising=False)
    # 关掉 TG 功能开关，避免「未配置 Token」告警混进断言。
    monkeypatch.setenv("TG_JOB_ENABLED", "false")
    monkeypatch.setenv("TG_BOT_INBOUND_ENABLED", "false")
    set_settings(None)
    yield
    set_settings(None)


@pytest.fixture
def fallback_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "debug-data"
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(root))
    return root


def _cover_cache_dir() -> Path:
    from crawler.cover_cache import cache_dir

    return cache_dir()


# ---------------------------------------------------------------------------
# NSFW 封面缓存
# ---------------------------------------------------------------------------


def test_cover_cache_defaults_to_data_volume(fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """容器默认写 /data 卷，重建容器不丢；/app 运行用户写不了，不能再当默认值。"""
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(Path("/app"),), writable=(DATA_ROOT,))

    assert _cover_cache_dir() == DATA_ROOT / "cover_cache"
    assert data_fallback_health_warnings() == []


def test_cover_cache_fallback_is_reported(fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))

    assert _cover_cache_dir() == fallback_root / "cover_cache"
    assert data_fallback_health_warnings() == [f"storage_data_fallback: /data/cover_cache -> {fallback_root / 'cover_cache'}"]


def test_cover_cache_legacy_app_path_still_falls_back_and_is_reported(fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """显式配成旧默认值 /app/data/cover_cache 的照旧兜底（不至于封面全挂），但要登记、能在 /health 看到。"""
    monkeypatch.setenv("COVER_CACHE_DIR", "/app/data/cover_cache")
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(Path("/app"),))

    assert _cover_cache_dir() == fallback_root / "cover_cache"
    assert data_fallback_health_warnings() == [f"storage_data_fallback: /app/data/cover_cache -> {fallback_root / 'cover_cache'}"]


def test_cover_cache_custom_path_is_kept_verbatim(tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """/data、/app 以外的显式路径原样用（写不了就当场报错），不兜底也不登记。"""
    custom = tmp_path / "custom-covers"
    monkeypatch.setenv("COVER_CACHE_DIR", str(custom))
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(DATA_ROOT, custom))

    assert _cover_cache_dir() == custom
    assert data_fallback_health_warnings() == []


def test_cover_cache_uses_fallback_root_silently_when_running_from_repo(fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    set_repo_runtime(monkeypatch, from_repo=True)
    install_writability(monkeypatch, blocked=(DATA_ROOT, Path("/app")))

    assert _cover_cache_dir() == fallback_root / "cover_cache"
    assert data_fallback_health_warnings() == []


# ---------------------------------------------------------------------------
# Blob 存储最后一级兜底
# ---------------------------------------------------------------------------


def test_blob_store_last_resort_fallback_is_reported(
    tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """配置的 Blob 目录建不出来时改写 /tmp 下的最后一级目录：要进登记表、只打一条告警。"""
    from core.storage import blob_store
    from ports import app_context
    from settings.all import Settings

    # 别的用例起过 lifespan 没收尾时，进程级 ctx 还挂着旧的 blob_store，get_blob_store() 会直接返回它。
    monkeypatch.setattr(app_context, "_CTX_SINGLETON", None)
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    configured = blocker / "blobs"  # 父路径是文件，mkdir 必失败（root 跑也一样）
    last_resort = tmp_path / "last-resort"
    monkeypatch.setattr(blob_store, "_LAST_RESORT_BLOB_DIR", last_resort, raising=False)
    monkeypatch.setattr(blob_store, "_BLOB_SINGLETON", None)
    set_repo_runtime(monkeypatch, from_repo=True)  # 设置里其余 /data 路径走强制本地兜底，登记表里只剩 Blob 这一条
    install_writability(monkeypatch, blocked=(DATA_ROOT,))
    set_settings(Settings(BLOB_STORE_DIR=str(configured)))
    caplog.set_level(logging.INFO)

    store = blob_store.get_blob_store()
    blob_store.get_blob_store()

    assert Path(store.root) == last_resort
    assert data_fallback_records() == [(str(configured), str(last_resort))]
    assert len(_fallback_warnings(caplog, str(configured), str(last_resort))) == 1


# ---------------------------------------------------------------------------
# 各存储自己的回退提示
# ---------------------------------------------------------------------------


def _fallback_warnings(caplog: pytest.LogCaptureFixture, configured: str, fallback: str) -> list[logging.LogRecord]:
    """针对同一个兜底（配置路径 -> 兜底路径）的告警：登记表的（配置路径/兜底路径）和各存储旧提示的（原路径/备用路径）都算。"""

    def pair(record: logging.LogRecord) -> tuple[object, object]:
        kv = getattr(record, "kv", None) or {}
        return kv.get("配置路径", kv.get("原路径")), kv.get("兜底路径", kv.get("备用路径"))

    return [r for r in caplog.records if r.levelno == logging.WARNING and pair(r) == (configured, fallback)]


def _settings_reload(_monkeypatch: pytest.MonkeyPatch):
    return reload_settings


def _crawler_config(_monkeypatch: pytest.MonkeyPatch):
    from crawler.config import load_crawler_config

    return load_crawler_config


def _crawler_admin_overrides(_monkeypatch: pytest.MonkeyPatch):
    from services.crawler import admin_runtime_snapshot

    return lambda: admin_runtime_snapshot.overrides_store().read()


def _webhook_outbox_shadow(_monkeypatch: pytest.MonkeyPatch):
    from integrations.webhook_outbox_shadow import SQLiteWebhookOutboxShadow

    settings = SimpleNamespace(WEBHOOK_OUTBOX_DB_PATH="/data/webhook_outbox.db")
    return lambda: SQLiteWebhookOutboxShadow(settings=settings)


def _persist_cache_db_path(monkeypatch: pytest.MonkeyPatch):
    from core.cache import persist_cache

    monkeypatch.setattr(persist_cache, "get_settings", lambda: SimpleNamespace(TG_BOT_DB_PATH="/data/tg_bot.db"))
    return persist_cache._db_path


def _tg_bot_storage_db_path(monkeypatch: pytest.MonkeyPatch):
    from tg_bot.storage import db as tg_db

    monkeypatch.setattr(tg_db, "get_settings", lambda: SimpleNamespace(TG_BOT_DB_PATH="/data/tg_bot.db"))
    return tg_db._db_path


_STORE_CALLS = [_settings_reload, _crawler_config, _crawler_admin_overrides, _webhook_outbox_shadow, _persist_cache_db_path, _tg_bot_storage_db_path]
_STORE_IDS = ["settings_tg_paths", "crawler_config", "crawler_admin_overrides", "webhook_outbox_shadow", "persist_cache", "tg_bot_storage"]


@pytest.mark.parametrize("make_call", _STORE_CALLS, ids=_STORE_IDS)
def test_dev_forced_fallback_logs_no_unwritable_warning(
    make_call, fallback_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """从仓库跑时 /data 路径一律改写到兜底目录，是有意的，不该打「不可写」——/data 根本没去试。"""
    set_repo_runtime(monkeypatch, from_repo=True)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))
    call = make_call(monkeypatch)
    caplog.set_level(logging.INFO)

    call()

    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING and "不可写" in r.getMessage()] == []


@pytest.mark.parametrize("make_call", _STORE_CALLS, ids=_STORE_IDS)
def test_container_fallback_is_warned_once_per_store(make_call, fallback_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """容器里真兜底：每个兜底只打一条（登记表那条），不再各存储自己再打一条。"""
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))
    call = make_call(monkeypatch)
    caplog.set_level(logging.INFO)

    call()
    log_new_data_fallbacks()  # core.runtime_env 登记的兜底由它补打（生产里是启动自检 / 探活）

    records = data_fallback_records()
    assert records
    for configured, fallback in records:
        assert len(_fallback_warnings(caplog, configured, fallback)) == 1, (configured, fallback)


# ---------------------------------------------------------------------------
# 日志初始化之前登记的兜底
# ---------------------------------------------------------------------------


def _resolve_crawler_db() -> Path:
    return resolve_file_with_data_fallback("/data/crawler/crawler.db", fallback_name="crawler/crawler.db", use_cache=False)[0]


def test_fallback_resolved_before_logging_init_is_logged_after_init(
    fallback_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """设置校验器在 init_logging 之前就解析路径；那时的告警走 lastResort、字段全丢。要等日志就绪后补打，且只打一次。"""
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))
    caplog.set_level(logging.INFO)
    root = logging.getLogger()
    saved = list(root.handlers)
    root.handlers.clear()  # 模拟 init_logging 之前：根 logger 还没有任何 handler
    try:
        _resolve_crawler_db()
    finally:
        root.handlers[:] = saved

    log_new_data_fallbacks()  # 日志就绪后（启动自检 / 探活）
    log_new_data_fallbacks()

    warnings = _fallback_warnings(caplog, "/data/crawler/crawler.db", str(fallback_root / "crawler" / "crawler.db"))
    assert len(warnings) == 1
    assert warnings[0].kv["配置路径"] == "/data/crawler/crawler.db"


def _probe_health() -> None:
    from api.health import _build_health_runtime_data

    _build_health_runtime_data(SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace())))


def _probe_readyz() -> None:
    from core.runtime_delivery_contract import evaluate_runtime_delivery_contract

    evaluate_runtime_delivery_contract(SimpleNamespace(state=SimpleNamespace(), routes=[]))


@pytest.mark.parametrize("probe", [_probe_health, _probe_readyz], ids=["health", "readyz"])
def test_probe_logs_fallback_recorded_after_startup(probe, fallback_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """启动自检之后才解析、由 core.runtime_env 登记的兜底（它不能打日志）：容器每 30 秒探一次 /readyz，就靠探活补打。"""
    from core.runtime_env import get_admin_init_password_path

    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))
    caplog.set_level(logging.INFO)
    # 预热：设置校验器等存储先解析完（生产里启动时就完成了）。不预热的话探活里现建设置，
    # 校验器登记兜底时会顺带补打，测不出探活本身有没有补打。
    probe()
    get_admin_init_password_path()

    probe()

    assert len(_fallback_warnings(caplog, "/data/.admin_init_password", str(fallback_root / ".admin_init_password"))) == 1


def test_repeated_container_fallback_in_group_is_not_counted_as_skip(
    fallback_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """同一个兜底第二次命中（同一操作里反复解析、探活）不打日志，也不能把分组汇总标成「含跳过」。"""
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))
    _resolve_crawler_db()  # 第一次：登记表照常告警
    caplog.set_level(logging.INFO)

    biz = bizlog.get_biz_logger("tests.storage_data_fallback_sources")
    with biz.group("container_fallback_repeat"):
        _resolve_crawler_db()
        data_fallback_health_warnings()

    conclusions = [r for r in caplog.records if "container_fallback_repeat" in r.getMessage() and "完成" in r.getMessage()]
    assert len(conclusions) == 1
    assert conclusions[0].levelno == logging.INFO, conclusions[0].getMessage()
    assert "含跳过" not in conclusions[0].getMessage()
