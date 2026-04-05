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


def test_phase2_hotspots_are_locked_in_all_guardrail_surfaces() -> None:
    sources = {
        ".github/workflows/ci.yml": _read(CI_WORKFLOW),
        ".pre-commit-config.yaml": _read(PRECOMMIT),
        "docs/CI_LAYERED_STRATEGY.md": _read(CI_STRATEGY),
        "docs/GOVERNANCE_LEDGER.md": _read(GOVERNANCE_LEDGER),
    }

    for label, content in sources.items():
        missing = [path for path in PHASE2_HOTSPOT_PATHS if path not in content]
        assert not missing, f"{label} 缺少 PR-18 Guardrails 2.0 热点路径: {missing}"


def test_ci_contract_step_mentions_phase2_guardrails() -> None:
    content = _read(CI_WORKFLOW)

    required = [
        "Run contract guardrail tests (PR gate)",
        "tests/contract/test_governance_guardrails_contract.py",
        "tests/contract/test_hotspot_guardrails_phase2_contract.py",
        "tests/contract/test_no_broad_exception_outside_boundaries.py",
    ]

    missing = [item for item in required if item not in content]
    assert not missing, f"CI workflow 缺少 PR-18 contract 锁门项: {missing}"


def test_docs_record_guardrails_20_expansion() -> None:
    docs = {
        "docs/GOVERNANCE_LEDGER.md": _read(GOVERNANCE_LEDGER),
        "docs/CI_LAYERED_STRATEGY.md": _read(CI_STRATEGY),
    }

    required = ["Guardrails 2.0", "services/crawler/usecases.py", "integrations/cloud115/client.py"]

    for label, content in docs.items():
        missing = [item for item in required if item not in content]
        assert not missing, f"{label} 缺少 Guardrails 2.0 说明: {missing}"
