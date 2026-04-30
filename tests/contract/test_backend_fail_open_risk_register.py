from __future__ import annotations

from pathlib import Path

from tools import guardrail_manifest

ROOT = Path(__file__).resolve().parents[2]
REGISTER = ROOT / "docs/superpowers/specs/2026-04-30-backend-fail-open-risk-register.md"

REQUIRED_RISK_IDS = {
    "admin-crawler-auth-boundary": "critical_fail_closed_required",
    "dedup-cleaner-no-client-fail-closed": "critical_fail_closed_required",
    "dedup-file-ops-no-client-fail-closed": "critical_fail_closed_required",
    "forward-bridge-subscription-accepted-scheduling": "critical_fail_closed_required",
    "web-access-open-many-limit-contract": "degrade_with_log_allowed",
    "tg-dispatch-message-swallowed-exception": "critical_observability_gap",
}


def _section_for(risk_id: str) -> str:
    text = REGISTER.read_text(encoding="utf-8")
    marker = f"### {risk_id}"
    start = text.index(marker)
    tail = text[start:]
    next_marker = tail.find("\n### ", len(marker))
    return tail if next_marker == -1 else tail[:next_marker]


def test_fail_open_risk_register_exists_and_lists_required_categories() -> None:
    assert REGISTER.exists()
    text = REGISTER.read_text(encoding="utf-8")

    for category in {
        "critical_fail_closed_required",
        "degrade_with_log_allowed",
        "best_effort_allowed",
        "legacy_compat_temporary",
        "critical_observability_gap",
    }:
        assert f"`{category}`" in text


def test_fail_open_risk_register_covers_backend_hardening_risks() -> None:
    for risk_id, category in REQUIRED_RISK_IDS.items():
        section = _section_for(risk_id)
        assert f"Category: `{category}`" in section
        assert "Owner:" in section
        assert "Status:" in section
        assert "Verification:" in section
        assert "Expiry:" in section


def test_guardrail_manifest_tracks_fail_open_register_contract() -> None:
    targets = set(guardrail_manifest.CONTRACT_GUARDRAIL_TESTS)
    assert "tests/contract/test_backend_fail_open_risk_register.py" in targets

    truth_sources = guardrail_manifest.GUARDRAIL_TRUTH_SOURCE_SURFACES
    assert "docs/superpowers/specs/2026-04-30-backend-fail-open-risk-register.md" in truth_sources["active_guardrail_docs_surface"]
