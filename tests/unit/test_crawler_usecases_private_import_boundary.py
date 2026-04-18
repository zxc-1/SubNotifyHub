from __future__ import annotations

import ast
from pathlib import Path


def _load_usecases_tree() -> ast.Module:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")
    return ast.parse(source, filename="services/crawler/usecases.py")


def _names_in(node: ast.AST) -> set[str]:
    return {child.id for child in ast.walk(node) if isinstance(child, ast.Name)}


def test_crawler_usecases_uses_only_boundary_snapshot_imports() -> None:
    tree = _load_usecases_tree()

    private_imports: list[str] = []
    imported_snapshot_symbols: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "services.crawler.admin_runtime_snapshot":
            imported_snapshot_symbols.update(alias.name for alias in node.names)
            private_imports.extend(alias.name for alias in node.names if alias.name.startswith("_"))

    assert private_imports == []
    assert {"deep_merge", "default_config_from_env", "sanitize_ui_config_tree"}.isdisjoint(imported_snapshot_symbols)


def test_crawler_usecases_does_not_create_legacy_snapshot_aliases() -> None:
    tree = _load_usecases_tree()

    legacy_alias_targets: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id.startswith("_"):
                    legacy_alias_targets.add(target.id)

    assert {"_read_overrides", "_write_overrides", "_deep_merge", "_default_config_from_env", "_sanitize_ui_config_tree"}.isdisjoint(
        legacy_alias_targets
    )


def test_crawler_usecases_load_ui_config_uses_public_builder_only() -> None:
    tree = _load_usecases_tree()

    load_ui_config = next(
        node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_load_ui_config"
    )
    names = _names_in(load_ui_config)

    assert "build_ui_config" in names
    assert {"_read_overrides", "_deep_merge", "_default_config_from_env", "_sanitize_ui_config_tree"}.isdisjoint(names)
    assert {"deep_merge", "default_config_from_env", "sanitize_ui_config_tree"}.isdisjoint(names)
