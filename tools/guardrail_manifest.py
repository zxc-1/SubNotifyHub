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

# Shared dependency, test configuration and runtime inputs affect every Python suite.
PYTHON_TEST_INPUT_PATTERNS = (
    "requirements/",
    "pyproject.toml",
    "pytest.ini",
    "conftest.py",
    "Dockerfile",
    "docker-compose.yaml",
    "docker-entrypoint.sh",
    ".github/actions/setup-python-deps/",
)

INTEGRATION_SURFACE_PATTERNS = (
    "admin/",
    "api/",
    "application/",
    "apps/",
    "bootstrap/",
    "core/",
    "crawler/",
    "domain/",
    "douban_hotlist/",
    "forward_bridge/",
    "integrations/",
    "notifier/",
    "ports/",
    "rex_bridge/",
    "services/",
    "settings/",
    "tg_bot/",
    "web_access/",
    "app.py",
    "sitecustomize.py",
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
    # `docs/` is intentionally ignored and no longer participates in CI contract truth sources.
    # Keep the surface key for workflow output compatibility, but do not classify any docs path as active.
    "active_guardrail_docs_surface": (),
}

ACTIVE_GUARDRAIL_DOC_MARKERS: dict[str, tuple[str, ...]] = {}

CONTRACT_GUARDRAIL_TESTS = (
    "tests/contract/test_admin_auth_surface_contract.py",
    "tests/contract/test_backend_hardening_guardrails.py",
    "tests/contract/test_ci_python_inputs_contract.py",
    "tests/contract/test_tmdb_hotspot_scorecard_contract.py",
    "tests/contract/test_no_broad_exception_outside_boundaries.py",
    "tests/contract/test_warn_fail_has_next_steps.py",
    "tests/contract/test_test_sources_self_contained_contract.py",
)

PR_GATE_EXTRA_CONTRACT_TESTS = (
    "tests/contract/test_plan3_alignment_contract.py",
    "tests/contract/test_netdisk_rapid_admin_api_contract.py",
    "tests/contract/test_netdisk_rapid_openlist_contract.py",
    "tests/contract/test_netdisk_rapid_115_contract.py",
    "tests/contract/test_netdisk_rapid_dynamic_storage_contract.py",
    "tests/contract/test_netdisk_rapid_dead_code_contract.py",
    "tests/contract/test_netdisk_rapid_batch_contract.py",
    "tests/contract/test_netdisk_rapid_e2e_contract.py",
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
