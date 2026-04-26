from __future__ import annotations

import ast
from pathlib import Path

PRODUCTION_ROOTS = (
    "tg_bot",
    "application",
    "services",
    "core",
    "integrations",
    "notifier",
    "bootstrap",
    "forward_bridge",
    "domain",
    "web_access",
    "ports",
    "settings",
    "crawler",
)

CALLBACK_COMPAT_PATH = Path("tg_bot/features/share/callback_compat.py")
CALLBACK_DEPS_TEST_PATH = Path("tests/unit/test_share_callbacks_dependency_registry.py")


def _function_source(path: Path, function_name: str) -> str:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            if segment is None:
                raise AssertionError(f"无法提取函数源码: {path}::{function_name}")
            return segment
    raise AssertionError(f"函数不存在: {path}::{function_name}")


def test_callback_compat_production_import_surface_is_empty() -> None:
    offenders: list[str] = []
    for root in PRODUCTION_ROOTS:
        root_path = Path(root)
        if not root_path.exists():
            continue
        for path in root_path.rglob("*.py"):
            normalized = path.as_posix()
            if normalized == CALLBACK_COMPAT_PATH.as_posix():
                continue
            source = path.read_text(encoding="utf-8")
            if "callback_compat" in source:
                offenders.append(normalized)

    assert offenders == []


def test_callback_compat_contract_is_legacy_export_zone_only() -> None:
    source = CALLBACK_COMPAT_PATH.read_text(encoding="utf-8")

    assert "build_share_entry_trace" in source
    assert 'import_module("tg_bot.features.share.service")' not in source
    assert 'import_module("tg_bot.features.share.share_submit_workflow")' in source


def test_share_callback_owner_contract_stays_on_dependency_registry_not_on_callback_compat() -> None:
    segment = _function_source(
        CALLBACK_DEPS_TEST_PATH,
        "test_share_callbacks_owner_uses_dependency_registry_without_compat_import",
    )

    assert "callback_compat" not in segment
