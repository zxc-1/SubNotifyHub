from __future__ import annotations

import importlib
from pathlib import Path


def test_test_helpers_modules_exist() -> None:
    project_root = Path(__file__).resolve().parents[2]

    assert (project_root / "tests" / "helpers" / "log_assertions.py").exists()
    assert (project_root / "tests" / "helpers" / "share_resolver_builders.py").exists()


def test_logging_contracts_use_shared_assertion_helpers() -> None:
    project_root = Path(__file__).resolve().parents[2]
    bizlog_contract = project_root / "tests" / "contract" / "test_bizlog_properties.py"

    assert "tests.helpers.log_assertions" in bizlog_contract.read_text(encoding="utf-8")


def test_share_resolver_hotspot_test_uses_helper_builder() -> None:
    project_root = Path(__file__).resolve().parents[2]
    hotspot_test = project_root / "tests" / "unit" / "share_resolver_hotspots_pr16_decision_finalize.py"

    assert "tests.helpers.share_resolver_builders" in hotspot_test.read_text(encoding="utf-8")


def test_crawler_admin_hotspot_test_uses_helper_builder() -> None:
    project_root = Path(__file__).resolve().parents[2]
    hotspot_test = project_root / "tests" / "unit" / "test_crawler_admin_handlers_pr10.py"

    assert "tests.helpers.share_resolver_builders" in hotspot_test.read_text(encoding="utf-8")


def test_crawler_admin_split_sibling_modules_import_cleanly() -> None:
    sibling_modules = [
        "tests.unit.test_crawler_admin_handlers_pr10_plan",
        "tests.unit.test_crawler_admin_handlers_pr10_subscription",
        "tests.unit.test_crawler_admin_handlers_pr10_run",
        "tests.unit.test_crawler_admin_handlers_pr10_factory",
    ]

    for module_name in sibling_modules:
        importlib.import_module(module_name)


def test_engineering_guardrails_contract_split_sibling_module_imports_cleanly() -> None:
    importlib.import_module("tests.contract.test_engineering_guardrails_rollout_contract_surface_outputs")


def test_decide_pr178_split_sibling_module_imports_cleanly() -> None:
    importlib.import_module("tests.unit.test_decide_decision_rules_direct_submodules_pr178_runtime_contract")


def test_share_resolver_runtime_hotspot_sibling_file_exists() -> None:
    project_root = Path(__file__).resolve().parents[2]
    sibling_test = project_root / "tests" / "unit" / "test_share_resolver_hotspots_pr16_runtime_delegate.py"

    assert sibling_test.exists()


def test_structured_log_basic_sibling_file_exists() -> None:
    project_root = Path(__file__).resolve().parents[2]
    sibling_test = project_root / "tests" / "contract" / "test_structured_log_properties_basic.py"

    assert sibling_test.exists()


def test_bizlog_property_sibling_files_exist() -> None:
    project_root = Path(__file__).resolve().parents[2]
    expected_files = [
        "test_bizlog_properties_behavior.py",
        "test_bizlog_properties_context.py",
        "test_bizlog_properties_runtime.py",
        "test_bizlog_properties_concurrency_sampling.py",
    ]

    for file_name in expected_files:
        sibling_test = project_root / "tests" / "contract" / file_name
        assert sibling_test.exists(), file_name
