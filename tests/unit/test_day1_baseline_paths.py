from __future__ import annotations

import scripts.day1_baseline as mod


def test_report_path_defaults_to_debug_baseline_dir(monkeypatch) -> None:
    monkeypatch.delenv("DEBUG_BASELINE_DIR", raising=False)
    path = mod.report_path_from_args("")
    assert "var/debug/baseline/day1-baseline-" in str(path)


def test_prepare_env_defaults_uses_debug_db_path(monkeypatch) -> None:
    monkeypatch.delenv("CRAWLER_DEV_DB_PATH", raising=False)
    defaults = mod.prepare_env_defaults()
    assert defaults["TG_BOT_DB_PATH"] == "var/debug/crawler/dev_run_once.db"
