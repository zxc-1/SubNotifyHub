"""Guardrail 共享 manifest 真相源。"""

from __future__ import annotations

STRICT_HOTSPOT_PATHS = (
    "tg_bot/app/dispatch_message.py",
    "tg_bot/features/cloud115",
    "tg_bot/features/share/callbacks.py",
    "douban_hotlist",
    "crawler/config.py",
    "services/crawler/usecases.py",
    "crawler/pipeline/run_job.py",
    "crawler/service_loops.py",
    "crawler/service.py",
    "crawler/subscriptions/loop.py",
    "tg_bot/features/hdhive/action_discovery.py",
    "tg_bot/common/parser_share.py",
    "tg_bot/infra/telegram_api.py",
    "services/dedup/services/scanner.py",
    "services/dedup/factory.py",
    "integrations/cd2_client.py",
    "integrations/cloud115/client.py",
    "api/webhook.py",
    "core/logging/logging_setup.py",
    "core/middleware/response_envelope.py",
    "application/usecases/share_resolver",
    "application/usecases/share_resolver/hints/hints_support.py",
    "integrations/share115",
    "notifier/mediahelp/format.py",
    "notifier/notifiers/aggregator.py",
    "notifier/telegram",
    "notifier/worker.py",
    "services/tgbot/usecases.py",
)

CLASSIFICATION_SURFACE_PRECEDENCE = (
    "workflow_surface",
    "pre_commit_surface",
    "guardrail_script_surface",
    "baseline_surface",
    "contract_surface",
    "active_guardrail_docs_surface",
)

GUARDRAIL_TRUTH_SOURCE_SURFACES = {
    "workflow_surface": (".github/workflows/",),
    "pre_commit_surface": (".pre-commit-config.yaml",),
    "guardrail_script_surface": (
        "scripts/ci_ban_patterns.sh",
        "tools/check_layering.py",
        "tools/check_modularity.py",
        "tools/check_human_readable_logs.py",
        "tools/scan_swallowed_exceptions.py",
    ),
    "baseline_surface": ("tools/baselines/",),
    "contract_surface": ("tests/contract/",),
    "active_guardrail_docs_surface": ("docs/superpowers/specs/2026-04-30-backend-fail-open-risk-register.md",),
}

ACTIVE_GUARDRAIL_DOC_MARKERS = {
    "docs/CI_LAYERED_STRATEGY.md": (
        "当前工程门禁分类词表与累积验证",
        "现行 PR gate",
        "guardrail truth source",
    ),
    "docs/GOVERNANCE_LEDGER.md": (
        "当前工程门禁分类词表与累积验证",
        "现行口径",
        "guardrail truth source",
    ),
}

CONTRACT_GUARDRAIL_TESTS = (
    "tests/contract/test_admin_auth_surface_contract.py",
    "tests/contract/test_backend_hardening_guardrails.py",
    "tests/contract/test_backend_fail_open_risk_register.py",
    "tests/contract/test_governance_guardrails_contract.py",
    "tests/contract/test_guardrail_truth_source_rollout_contract.py",
    "tests/contract/test_hotspot_guardrails_phase2_contract.py",
    "tests/contract/test_tmdb_hotspot_scorecard_contract.py",
    "tests/contract/test_no_broad_exception_outside_boundaries.py",
    "tests/contract/test_warn_fail_has_next_steps.py",
)

PR_GATE_EXTRA_CONTRACT_TESTS = (
    "tests/contract/test_plan3_alignment_contract.py",
    "tests/contract/test_engineering_guardrails_rollout_contract.py",
    "tests/contract/test_governance_phase_d_contract.py",
)


def iter_pr_gate_contract_targets() -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for target in (*PR_GATE_EXTRA_CONTRACT_TESTS, *CONTRACT_GUARDRAIL_TESTS):
        seen.setdefault(target, None)
    return tuple(seen)


DOC_ONLY_PATTERNS = (
    "docs/",
    "README.md",
)
