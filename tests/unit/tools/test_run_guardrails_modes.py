from __future__ import annotations

import argparse
from types import SimpleNamespace

import pytest

import tools.run_guardrails as run_guardrails


def test_run_guardrails_local_mode_excludes_tree_hygiene_by_default() -> None:
    result = run_guardrails.resolve_checks(mode="local")

    assert "tools.check_tree_clean:worktree-hygiene" not in result
    assert "tools.check_tree_clean:release-surface" in result


def test_run_guardrails_local_mode_includes_human_readable_logs_check() -> None:
    result = run_guardrails.resolve_checks(mode="local")

    assert "tools.check_human_readable_logs" in result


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


@pytest.mark.parametrize("mode", ["local", "ci", "full"])
def test_run_guardrails_main_dispatches_specs_for_mode(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    seen: list[str] = []

    def fake_run(spec: str) -> int:
        seen.append(spec)
        return 0

    monkeypatch.setattr(run_guardrails, "_run", fake_run)

    assert run_guardrails.main(["--mode", mode]) == 0
    assert seen == list(run_guardrails.resolve_checks(mode=mode))


def test_run_guardrails_main_returns_non_zero_when_any_check_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def fake_run(spec: str) -> int:
        seen.append(spec)
        return 1 if spec == "tools.guardrail_targets:check-modularity" else 0

    monkeypatch.setattr(run_guardrails, "_run", fake_run)

    assert run_guardrails.main(["--mode", "ci"]) == 2
    assert seen == list(run_guardrails.resolve_checks(mode="ci"))


def test_run_dispatches_selector_arguments_to_main(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake_import_module(name: str) -> SimpleNamespace:
        assert name == "tools.guardrail_targets"

        def main(argv: list[str]) -> int:
            seen.append(argv)
            return 0

        return SimpleNamespace(main=main, __file__="guardrail_targets.py")

    monkeypatch.setattr(run_guardrails.importlib, "import_module", fake_import_module)

    assert run_guardrails._run("tools.guardrail_targets:check-modularity") == 0
    assert seen == [["check-modularity"]]


def test_run_supports_zero_arg_main(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []

    def fake_import_module(name: str) -> SimpleNamespace:
        assert name == "tools.check_config_access"

        def main() -> int:
            called.append("ok")
            return 0

        return SimpleNamespace(main=main, __file__="check_config_access.py")

    monkeypatch.setattr(run_guardrails.importlib, "import_module", fake_import_module)

    assert run_guardrails._run("tools.check_config_access") == 0
    assert called == ["ok"]


def test_run_passes_empty_argv_to_optional_main(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str] | None] = []

    def fake_import_module(name: str) -> SimpleNamespace:
        assert name == "tools.check_modularity"

        def main(argv: list[str] | None = None) -> int:
            parser = argparse.ArgumentParser()
            parser.add_argument("--expected", action="store_true")
            parser.parse_args(argv)
            seen.append(argv)
            return 0

        return SimpleNamespace(main=main, __file__="check_modularity.py")

    monkeypatch.setattr(run_guardrails.importlib, "import_module", fake_import_module)
    monkeypatch.setattr(run_guardrails.sys, "argv", ["run_guardrails.py", "--mode", "local"])

    assert run_guardrails._run("tools.check_modularity") == 0
    assert seen == [[]]
