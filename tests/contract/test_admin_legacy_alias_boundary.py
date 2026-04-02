from __future__ import annotations

import ast
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ADMIN_DEDUP_API_PATH = PROJECT_ROOT / "admin" / "routes_dedup_api.py"


def _read_tree(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_admin_dedup_api_keeps_thin_canonical_alias_contract() -> None:
    tree = _read_tree(ADMIN_DEDUP_API_PATH)

    imported_canonical_router = False
    include_calls: list[tuple[str | None, bool]] = []
    local_route_defs: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "services.dedup.api":
            for alias in node.names:
                if alias.name == "router" and alias.asname == "canonical_router":
                    imported_canonical_router = True

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute):
                    if isinstance(decorator.func.value, ast.Name) and decorator.func.value.id == "router":
                        local_route_defs.append(node.name)

        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "router":
                if node.func.attr == "include_router" and node.args:
                    first_arg = node.args[0]
                    if isinstance(first_arg, ast.Name):
                        prefix = None
                        for keyword in node.keywords:
                            if keyword.arg == "prefix" and isinstance(keyword.value, ast.Constant):
                                prefix = keyword.value.value
                        include_calls.append((first_arg.id, prefix == "/admin"))

    assert imported_canonical_router
    assert include_calls.count(("canonical_router", True)) == 1
    assert include_calls.count(("canonical_router", False)) == 1
    assert local_route_defs == []


def test_project_does_not_reintroduce_env_local_path_symbol_usage() -> None:
    offenders: list[str] = []

    for path in sorted(PROJECT_ROOT.rglob("*.py")):
        rel = path.relative_to(PROJECT_ROOT)
        rel_str = str(rel).replace("\\", "/")
        if rel_str in {
            "admin/routes_base.py",
            "tests/contract/test_admin_legacy_alias_boundary.py",
        }:
            continue
        if any(part.startswith(".") for part in rel.parts):
            continue
        if "__pycache__" in rel_str or ".venv" in rel_str:
            continue

        try:
            tree = _read_tree(path)
        except SyntaxError:
            continue

        direct_name_imports: set[str] = set()
        module_aliases: set[str] = set()

        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if node.module == "admin.routes_base":
                    for alias in node.names:
                        bound_name = alias.asname or alias.name
                        if alias.name == "ENV_LOCAL_PATH":
                            direct_name_imports.add(bound_name)
                elif node.module == "admin":
                    for alias in node.names:
                        if alias.name == "routes_base":
                            module_aliases.add(alias.asname or alias.name)
                elif node.level and node.module is None:
                    for alias in node.names:
                        if alias.name == "routes_base":
                            module_aliases.add(alias.asname or alias.name)

            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "admin.routes_base":
                        module_aliases.add(alias.asname or alias.name.split(".")[-1])

        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id in direct_name_imports:
                offenders.append(f"{rel_str}:{node.lineno}:direct_import")
            elif isinstance(node, ast.Attribute) and node.attr == "ENV_LOCAL_PATH" and isinstance(node.value, ast.Name) and node.value.id in module_aliases:
                offenders.append(f"{rel_str}:{node.lineno}:module_attr")

    assert offenders == []
