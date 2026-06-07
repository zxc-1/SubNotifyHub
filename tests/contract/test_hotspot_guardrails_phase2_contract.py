import importlib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "ci.yml"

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


def test_phase2_hotspots_are_locked_in_shared_registry() -> None:
    strict_hotspot_paths = importlib.import_module("tools.guardrail_manifest").STRICT_HOTSPOT_PATHS
    missing_in_registry = [path for path in PHASE2_HOTSPOT_PATHS if path not in strict_hotspot_paths]
    assert not missing_in_registry, f"共享 strict hotspot registry 缺少 PR-18 Guardrails 2.0 热点路径: {missing_in_registry}"


def test_ci_contract_step_mentions_phase2_guardrails() -> None:
    content = _read(CI_WORKFLOW)
    contract_guardrail_tests = importlib.import_module("tools.guardrail_manifest").CONTRACT_GUARDRAIL_TESTS

    assert "Run contract guardrail tests (PR gate)" in content
    assert "tests/contract/test_tmdb_hotspot_scorecard_contract.py" in contract_guardrail_tests
    assert "python -m tools.guardrail_targets pr-gate-contract" in content
