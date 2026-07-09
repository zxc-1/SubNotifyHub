from __future__ import annotations

from crawler import config as crawler_config
from crawler.config import load_crawler_config


def test_load_crawler_config_reads_browser_profile_fields(monkeypatch):
    monkeypatch.setattr(crawler_config, "read_override_file", lambda: {})
    monkeypatch.setenv("CRAWLER_BROWSER_LOCALE", "en-US")
    monkeypatch.setenv("CRAWLER_BROWSER_TIMEZONE", "UTC")
    monkeypatch.setenv("CRAWLER_BROWSER_TYPE", "firefox")

    cfg = load_crawler_config()

    assert cfg.network_locale == "en-US"
    assert cfg.network_timezone_id == "UTC"
    assert cfg.browser_type == "firefox"


def test_load_crawler_config_defaults_browser_type_to_chromium(monkeypatch):
    monkeypatch.delenv("CRAWLER_BROWSER_TYPE", raising=False)
    cfg = load_crawler_config()
    assert cfg.browser_type == "chromium"


def test_load_crawler_config_reads_circuit_controls(monkeypatch):
    monkeypatch.setenv("CRAWLER_CIRCUIT_FAIL_THRESHOLD", "7")
    monkeypatch.setenv("CRAWLER_CIRCUIT_COOL_DOWN_S", "42.5")
    monkeypatch.setenv("CRAWLER_CIRCUIT_COOL_DOWN_JITTER_S", "5.5")

    cfg = load_crawler_config()

    assert cfg.circuit_fail_threshold == 7
    assert cfg.circuit_cool_down_s == 42.5
    assert cfg.circuit_cool_down_jitter_s == 5.5


def test_load_crawler_config_reads_web_access_controls(monkeypatch):
    monkeypatch.setenv("CRAWLER_WEB_ACCESS_ENABLED", "0")
    monkeypatch.setenv("CRAWLER_WEB_ACCESS_TIMEOUT_S", "12.5")
    monkeypatch.setenv("CRAWLER_WEB_ACCESS_MAX_ATTEMPTS", "3")
    monkeypatch.setenv("CRAWLER_WEB_ACCESS_SESSION_TTL_S", "1800")
    monkeypatch.setenv("CRAWLER_WEB_ACCESS_PREHEAT_ENABLED", "1")
    monkeypatch.setenv("CRAWLER_WEB_ACCESS_PREHEAT_INTERVAL_S", "480")

    cfg = load_crawler_config()

    assert cfg.web_access_enabled is False
    assert cfg.web_access_timeout_s == 12.5
    assert cfg.web_access_max_attempts == 3
    assert cfg.web_access_session_ttl_s == 1800.0
    assert cfg.web_access_preheat_enabled is True
    assert cfg.web_access_preheat_interval_s == 480.0


def test_load_crawler_config_preserves_subminute_web_access_session_ttl(monkeypatch):
    monkeypatch.setattr(crawler_config, "read_override_file", lambda: {})
    monkeypatch.setenv("CRAWLER_WEB_ACCESS_SESSION_TTL_S", "30")

    cfg = load_crawler_config()

    assert cfg.web_access_session_ttl_s == 30.0


def test_load_crawler_config_reads_web_access_values_without_legacy_aliases(monkeypatch):
    monkeypatch.setenv("CRAWLER_WEB_ACCESS_TIMEOUT_S", "18")
    monkeypatch.setenv("CRAWLER_WEB_ACCESS_MAX_ATTEMPTS", "4")

    cfg = load_crawler_config()

    assert cfg.web_access_timeout_s == 18.0
    assert cfg.web_access_max_attempts == 4


def test_load_crawler_config_ignores_legacy_cd2_notify_env_alias(monkeypatch):
    monkeypatch.delenv("CRAWLER_DELIVER_NOTIFY_ENABLED", raising=False)
    monkeypatch.setenv("CRAWLER_DELIVER_CD2_NOTIFY_ENABLED", "0")

    cfg = load_crawler_config()

    assert cfg.deliver_notify_enabled is True
    assert not hasattr(cfg, "deliver_cd2_notify_enabled")


def test_load_crawler_config_exposes_new_terminal_notify_field_names(monkeypatch):
    monkeypatch.setenv("CRAWLER_DELIVER_NOTIFY_ENABLED", "1")

    cfg = load_crawler_config()

    assert hasattr(cfg, "deliver_notify_success")
    assert hasattr(cfg, "deliver_notify_failed")
    assert not hasattr(cfg, "deliver_cd2_notify_success")
    assert not hasattr(cfg, "deliver_cd2_notify_failed")


def test_load_crawler_config_reads_terminal_notify_flags_from_deliver_block(monkeypatch):
    monkeypatch.setattr(
        crawler_config,
        "read_override_file",
        lambda: {"deliver": {"notify_success": False, "notify_failed": True}},
    )

    cfg = load_crawler_config()

    assert cfg.deliver_notify_success is False
    assert cfg.deliver_notify_failed is True


def test_load_crawler_config_ignores_legacy_cd2_notify_override_block(monkeypatch):
    monkeypatch.delenv("CRAWLER_DELIVER_NOTIFY_ENABLED", raising=False)
    monkeypatch.setattr(
        crawler_config,
        "read_override_file",
        lambda: {
            "deliver_cd2": {
                "notify_enabled": False,
                "notify_success": False,
                "notify_failed": False,
            }
        },
    )

    cfg = load_crawler_config()

    assert cfg.deliver_notify_enabled is True
    assert cfg.deliver_notify_success is True
    assert cfg.deliver_notify_failed is True
