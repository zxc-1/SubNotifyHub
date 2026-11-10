"""存储路径兜底在同一操作里重复命中时，不能把分组汇总标成「含跳过」。

TG 两个路径在 Settings 校验器里解析：管理页保存配置会 reload_settings_strict()，校验器重跑，
重复命中就记进保存操作的分组。另外三处按调用解析，配置未预先解析时同理。
从仓库跑（dev）时强制本地兜底不打日志；容器（container）里真兜底由登记表打一条，之后重复命中不再打。
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from core.data_paths import clear_data_path_cache
from core.logging.bizlog import get_biz_logger
from settings.runtime import reload_settings, set_settings
from tests.unit.storage_fallback_support import DATA_ROOT, install_writability, set_repo_runtime

biz = get_biz_logger("tests.static_path_fallback_repeats")


@pytest.fixture(autouse=True, params=["dev", "container"])
def _force_data_fallback(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path):
    root = tmp_path / "fallback_root"
    root.mkdir()
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(root))
    set_repo_runtime(monkeypatch, from_repo=request.param == "dev")
    install_writability(monkeypatch, blocked=(DATA_ROOT,))
    for name in ("TG_BOT_DB_PATH", "TG_BOT_POLL_OFFSET_PATH", "WEBHOOK_OUTBOX_DB_PATH"):
        monkeypatch.delenv(name, raising=False)
    # 关掉 TG 功能开关，避免「未配置 Token」这条（每次都计数的）告警混进断言。
    monkeypatch.setenv("TG_JOB_ENABLED", "false")
    monkeypatch.setenv("TG_BOT_INBOUND_ENABLED", "false")
    clear_data_path_cache()
    set_settings(None)
    yield
    set_settings(None)
    clear_data_path_cache()


def _settings_reload(_monkeypatch: pytest.MonkeyPatch):
    return reload_settings


def _tg_bot_storage_db_path(monkeypatch: pytest.MonkeyPatch):
    from tg_bot.storage import db as tg_db

    monkeypatch.setattr(tg_db, "get_settings", lambda: SimpleNamespace(TG_BOT_DB_PATH="/data/tg_bot.db"))
    return tg_db._db_path


def _persist_cache_db_path(monkeypatch: pytest.MonkeyPatch):
    from core.cache import persist_cache

    monkeypatch.setattr(persist_cache, "get_settings", lambda: SimpleNamespace(TG_BOT_DB_PATH="/data/tg_bot.db"))
    return persist_cache._db_path


def _webhook_outbox_shadow(_monkeypatch: pytest.MonkeyPatch):
    from integrations.webhook_outbox_shadow import SQLiteWebhookOutboxShadow

    settings = SimpleNamespace(WEBHOOK_OUTBOX_DB_PATH="/data/webhook_outbox.db")
    return lambda: SQLiteWebhookOutboxShadow(settings=settings)


@pytest.mark.parametrize(
    "make_call",
    [_settings_reload, _tg_bot_storage_db_path, _persist_cache_db_path, _webhook_outbox_shadow],
    ids=["settings_tg_paths", "tg_bot_storage", "persist_cache", "webhook_outbox_shadow"],
)
def test_repeated_static_path_fallback_is_not_counted_as_skip(make_call, monkeypatch, caplog) -> None:
    call = make_call(monkeypatch)
    call()  # 第一次：容器里登记表照常告警
    caplog.set_level(logging.INFO)

    title = f"static_path_fallback_repeat_{make_call.__name__}"
    with biz.group(title):
        call()

    conclusions = [r for r in caplog.records if title in r.getMessage() and "完成" in r.getMessage()]
    assert len(conclusions) == 1
    record = conclusions[0]
    assert record.levelno == logging.INFO, f"{record.getMessage()} kv={getattr(record, 'kv', None)}"
    assert "含跳过" not in record.getMessage()
