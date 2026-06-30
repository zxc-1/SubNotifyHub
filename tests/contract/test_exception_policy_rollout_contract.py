from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BASELINE_PATH = PROJECT_ROOT / "tools" / "baselines" / "broad_exception_paths.txt"


def test_key_paths_do_not_add_new_broad_exception_blocks() -> None:
    baseline_lines = [line.strip() for line in BASELINE_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]

    assert all(not line.startswith("admin/routes_config.py::") for line in baseline_lines)
    assert all(not line.startswith("services/admin_config/hdhive_accounts.py::") for line in baseline_lines)
    assert any(line.startswith("tg_bot/common/parser_share.py::") for line in baseline_lines)
