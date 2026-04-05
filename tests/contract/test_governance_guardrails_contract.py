from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

CI_WORKFLOW = PROJECT_ROOT / ".github/workflows/ci.yml"
PRECOMMIT = PROJECT_ROOT / ".pre-commit-config.yaml"
CI_DOC = PROJECT_ROOT / "docs/CI_LAYERED_STRATEGY.md"
EXCEPTION_DOC = PROJECT_ROOT / "docs/EXCEPTION_HANDLING.md"
GOVERNANCE_LEDGER = PROJECT_ROOT / "docs/GOVERNANCE_LEDGER.md"

STRICT_HOTSPOT_PATHS = [
    "tg_bot/features/cloud115",
    "douban_hotlist",
    "crawler/config.py",
    "services/crawler/usecases.py",
    "crawler/pipeline/run_job.py",
    "crawler/service_loops.py",
    "crawler/service.py",
    "crawler/subscriptions/loop.py",
    "tg_bot/features/hdhive/action_discovery.py",
    "tg_bot/infra/telegram_api.py",
    "services/dedup/services/scanner.py",
    "integrations/cd2_client.py",
    "integrations/cloud115/client.py",
    "api/webhook.py",
    "core/middleware/response_envelope.py",
    "application/usecases/share_resolver",
    "integrations/share115",
    "notifier/mediahelp/format.py",
    "notifier/notifiers/aggregator.py",
    "notifier/telegram",
    "notifier/worker.py",
    "services/tgbot/usecases.py",
]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_governance_ledger_exists_and_defines_required_rules() -> None:
    assert GOVERNANCE_LEDGER.exists(), "docs/GOVERNANCE_LEDGER.md 必须存在，用于记录本轮治理台账规则"
    content = _read(GOVERNANCE_LEDGER)

    required_markers = [
        "每个 PR 必须声明",
        "风险类型",
        "keep",
        "remove-later",
        "dead-candidate",
        "strict hotspot",
        "Git 基线异常",
        "changed-only",
        "broad-exception contract",
        "已进入 PR gate",
    ]

    missing = [marker for marker in required_markers if marker not in content]
    assert not missing, f"GOVERNANCE_LEDGER 缺少关键治理规则: {missing}"


def test_strict_hotspot_bundle_stays_in_sync_across_ci_docs_and_precommit() -> None:
    sources = {
        ".github/workflows/ci.yml": _read(CI_WORKFLOW),
        ".pre-commit-config.yaml": _read(PRECOMMIT),
        "docs/CI_LAYERED_STRATEGY.md": _read(CI_DOC),
    }

    for label, content in sources.items():
        missing = [path for path in STRICT_HOTSPOT_PATHS if path not in content]
        assert not missing, f"{label} 缺少 strict hotspot 路径: {missing}"


def test_exception_doc_explains_git_baseline_anomaly_fallback() -> None:
    content = _read(EXCEPTION_DOC)

    required_markers = [
        "--changed-only",
        "--paths",
        "Git 基线异常",
        "strict hotspot",
    ]

    missing = [marker for marker in required_markers if marker not in content]
    assert not missing, f"异常处理文档缺少 Git 基线异常时的执行指引: {missing}"


def test_ci_strategy_declares_single_active_layering_truth_source() -> None:
    content = _read(CI_DOC)

    required_markers = [
        "check_layering.py is the only active merge gate.",
        "check_layering_imports.py stays offline until its rules match the live gate.",
        "tests/contract/test_no_broad_exception_outside_boundaries.py",
    ]

    missing = [marker for marker in required_markers if marker not in content]
    assert not missing, f"CI 分层策略文档缺少 Task 1 护栏说明: {missing}"
