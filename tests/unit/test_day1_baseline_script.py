from __future__ import annotations

from pathlib import Path

from scripts import day1_baseline


def test_day1_baseline_defaults_use_debug_output_root(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(tmp_path / "debug-root"))

    defaults = day1_baseline.prepare_env_defaults()
    report_path = day1_baseline.report_path_from_args("")

    assert defaults["TG_BOT_DB_PATH"] == str(tmp_path / "debug-root" / "baseline" / "day1" / "tg_bot.db")
    assert report_path.parent == tmp_path / "debug-root" / "baseline" / "day1"
    assert report_path.name.startswith("day1-baseline-")
    assert report_path.suffix == ".json"
