import importlib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "ci.yml"
PRECOMMIT = PROJECT_ROOT / ".pre-commit-config.yaml"
CI_STRATEGY = PROJECT_ROOT / "docs" / "CI_LAYERED_STRATEGY.md"
GOVERNANCE_LEDGER = PROJECT_ROOT / "docs" / "GOVERNANCE_LEDGER.md"

PHASE2_HOTSPOT_PATHS = [
    "services/crawler/usecases.py",
    "crawler/pipeline/run_job.py",
    "crawler/service_loops.py",
    "tg_bot/features/hdhive/action_discovery.py",
    "tg_bot/infra/telegram_api.py",
    "services/dedup/services/scanner.py",
    "integrations/cd2_client.py",
    "integrations/cloud115/client.py",
]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_phase2_hotspots_are_locked_in_shared_registry_and_docs_explain_ownership() -> None:
    strict_hotspot_paths = importlib.import_module("tools.guardrail_manifest").STRICT_HOTSPOT_PATHS
    missing_in_registry = [path for path in PHASE2_HOTSPOT_PATHS if path not in strict_hotspot_paths]
    assert not missing_in_registry, f"共享 strict hotspot registry 缺少 PR-18 Guardrails 2.0 热点路径: {missing_in_registry}"

    sources = {
        "docs/CI_LAYERED_STRATEGY.md": _read(CI_STRATEGY),
        "docs/GOVERNANCE_LEDGER.md": _read(GOVERNANCE_LEDGER),
    }

    for _label, content in sources.items():
        assert "Guardrails 2.0" in content
        assert "tools/guardrail_manifest.py::STRICT_HOTSPOT_PATHS" in content
        assert "registry" in content or "机器真相源" in content


def test_ci_contract_step_mentions_phase2_guardrails() -> None:
    content = _read(CI_WORKFLOW)
    contract_guardrail_tests = importlib.import_module("tools.guardrail_manifest").CONTRACT_GUARDRAIL_TESTS

    assert "Run contract guardrail tests (PR gate)" in content
    assert "tests/contract/test_hotspot_guardrails_phase2_contract.py" in contract_guardrail_tests
    assert "tests/contract/test_tmdb_hotspot_scorecard_contract.py" in contract_guardrail_tests
    assert "from tools.guardrail_manifest import CONTRACT_GUARDRAIL_TESTS" in content


def test_docs_record_guardrails_20_expansion() -> None:
    docs = {
        "docs/GOVERNANCE_LEDGER.md": _read(GOVERNANCE_LEDGER),
        "docs/CI_LAYERED_STRATEGY.md": _read(CI_STRATEGY),
    }

    required = ["Guardrails 2.0", "tools/guardrail_manifest.py::STRICT_HOTSPOT_PATHS", "owner"]

    for label, content in docs.items():
        missing = [item for item in required if item not in content]
        assert not missing, f"{label} 缺少 Guardrails 2.0 说明: {missing}"


def test_docs_lock_current_layering_gate_and_broad_exception_contract() -> None:
    ci_strategy = _read(CI_STRATEGY)
    ci_required_markers = [
        "check_layering.py",
        "active merge gate",
        "check_layering_imports.py",
        "offline",
        "现行 PR gate",
        "contract step",
        "broad-exception",
        "docs-only",
        "baseline-only",
        "显式验证",
    ]
    ci_missing = [item for item in ci_required_markers if item not in ci_strategy]
    assert not ci_missing, f"docs/CI_LAYERED_STRATEGY.md 缺少当前分层门禁与 broad-exception contract 关键事实: {ci_missing}"

    governance_ledger = _read(GOVERNANCE_LEDGER)
    ledger_required_markers = [
        "broad-exception",
        "现行 PR gate",
        "docs-only",
        "baseline-only",
        "显式验证",
    ]
    ledger_missing = [item for item in ledger_required_markers if item not in governance_ledger]
    assert not ledger_missing, f"docs/GOVERNANCE_LEDGER.md 缺少 broad-exception contract 的现行门禁事实台账: {ledger_missing}"
