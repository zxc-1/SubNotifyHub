from __future__ import annotations

from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[2] / "application/usecases/share_resolver/decision_rules.py"


def test_decision_rules_no_longer_owns_multiple_policy_families() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "def _load_" not in source
    assert "import_module(" not in source
    assert "from .decision_policy import (" in source
    assert "from .decision_result import (" in source
    assert "from .decision_ports import _tmdb_matcher" in source
    assert "def _episode_aware_fastpass(" not in source
    assert "async def _maybe_fill_top_year_and_repick(" not in source
    assert "async def _single_candidate_auto_upgrade(" not in source
    assert "def _apply_auto_strength_rules(" not in source
    assert "def _apply_evidence_gate(" not in source
    assert "def _build_auto_pick_context(" not in source
