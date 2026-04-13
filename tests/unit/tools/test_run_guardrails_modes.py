from __future__ import annotations

import pytest

import tools.run_guardrails as run_guardrails


def test_run_guardrails_local_mode_excludes_tree_hygiene_by_default() -> None:
    result = run_guardrails.resolve_checks(mode="local")

    assert "tools.check_tree_clean:worktree-hygiene" not in result
    assert "tools.check_tree_clean:release-surface" in result


def test_run_guardrails_ci_mode_uses_shared_strict_hotspot_check() -> None:
    result = run_guardrails.resolve_checks(mode="ci")

    assert "tools.guardrail_targets:check-modularity" in result
    assert "tools.check_tree_clean:worktree-hygiene" not in result


def test_run_guardrails_full_mode_adds_worktree_hygiene() -> None:
    result = run_guardrails.resolve_checks(mode="full")

    assert "tools.guardrail_targets:check-modularity" in result
    assert "tools.check_tree_clean:worktree-hygiene" in result


def test_run_guardrails_uses_shared_hotspot_registry() -> None:
    from tools.guardrail_targets import STRICT_HOTSPOT_PATHS

    assert "services/crawler/usecases.py" in STRICT_HOTSPOT_PATHS


def test_run_guardrails_rejects_unknown_mode() -> None:
    with pytest.raises(ValueError, match="Unsupported guardrail mode"):
        run_guardrails.resolve_checks(mode="wat")
