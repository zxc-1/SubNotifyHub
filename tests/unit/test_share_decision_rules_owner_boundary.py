from __future__ import annotations

from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[2] / "application/usecases/share_resolver/decision_rules.py"


def test_decision_rules_no_longer_owns_multiple_policy_families() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "def _load_" not in source
    assert "import_module(" not in source
