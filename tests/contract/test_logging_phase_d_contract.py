from __future__ import annotations

from pathlib import Path


def test_logging_phase_d_contract_requires_current_unlock_record() -> None:
    text = Path("docs/GOVERNANCE_LEDGER.md").read_text(encoding="utf-8")
    assert "phase-d-logging-fail-open-unlock" in text
