from __future__ import annotations

import ast
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ADMIN_DEDUP_API_PATH = PROJECT_ROOT / "admin" / "routes_dedup_api.py"
IGNORED_ENV_LOCAL_PATH_SCAN_TARGETS = {
    "admin/routes_base.py",
    "tests/contract/test_admin_legacy_alias_boundary.py",
}


def _read_tree(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _read_tree_or_none(path: Path) -> ast.AST | None:
    try:
        return _read_tree(path)
    except SyntaxError:
        return None


def _imports_canonical_router(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.module != "services.dedup.api":
            continue
        for alias in node.names:
            if alias.name == "router" and alias.asname == "canonical_router":
                return True
    return False


def _is_router_decorator(decorator: ast.expr) -> bool:
    return (
        isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and isinstance(decorator.func.value, ast.Name)
        and decorator.func.value.id == "router"
    )


def _collect_local_route_defs(tree: ast.AST) -> list[str]:
    local_route_defs: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if any(_is_router_decorator(decorator) for decorator in node.decorator_list):
            local_route_defs.append(node.name)
    return local_route_defs


def _include_router_uses_admin_prefix(node: ast.Call) -> bool:
    for keyword in node.keywords:
        if keyword.arg == "prefix" and isinstance(keyword.value, ast.Constant):
            return keyword.value.value == "/admin"
    return False


def _extract_include_router_call(node: ast.AST) -> tuple[str, bool] | None:
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return None
    if not isinstance(node.func.value, ast.Name) or node.func.value.id != "router":
        return None
    if node.func.attr != "include_router" or not node.args:
        return None

    first_arg = node.args[0]
    if not isinstance(first_arg, ast.Name):
        return None
    return first_arg.id, _include_router_uses_admin_prefix(node)


def _collect_include_router_calls(tree: ast.AST) -> list[tuple[str, bool]]:
    include_calls: list[tuple[str, bool]] = []
    for node in ast.walk(tree):
        include_call = _extract_include_router_call(node)
        if include_call is not None:
            include_calls.append(include_call)
    return include_calls


def _iter_project_python_files(root: Path) -> list[tuple[Path, str]]:
    python_files: list[tuple[Path, str]] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        rel_str = str(rel).replace("\\", "/")
        if rel_str in IGNORED_ENV_LOCAL_PATH_SCAN_TARGETS:
            continue
        if any(part.startswith(".") for part in rel.parts):
            continue
        if "__pycache__" in rel_str or ".venv" in rel_str:
            continue
        python_files.append((path, rel_str))
    return python_files


def _is_routes_base_import_from(node: ast.ImportFrom) -> bool:
    if node.module == "admin.routes_base":
        return True
    return bool(node.level and node.module == "routes_base")


def _extract_direct_env_local_imports(node: ast.ImportFrom) -> set[str]:
    if not _is_routes_base_import_from(node):
        return set()
    return {alias.asname or alias.name for alias in node.names if alias.name == "ENV_LOCAL_PATH"}


def _extract_module_aliases_from_import_from(node: ast.ImportFrom) -> set[str]:
    if node.module == "admin":
        return {alias.asname or alias.name for alias in node.names if alias.name == "routes_base"}
    if node.level and node.module is None:
        return {alias.asname or alias.name for alias in node.names if alias.name == "routes_base"}
    return set()


def _extract_module_aliases_from_import(node: ast.Import) -> set[str]:
    return {alias.asname or alias.name.split(".")[-1] for alias in node.names if alias.name == "admin.routes_base"}


def _collect_env_local_path_bindings(tree: ast.AST) -> tuple[set[str], set[str]]:
    direct_name_imports: set[str] = set()
    module_aliases: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            direct_name_imports.update(_extract_direct_env_local_imports(node))
            module_aliases.update(_extract_module_aliases_from_import_from(node))
            continue
        if isinstance(node, ast.Import):
            module_aliases.update(_extract_module_aliases_from_import(node))

    return direct_name_imports, module_aliases


def _format_direct_env_local_path_offender(
    node: ast.AST,
    rel_str: str,
    direct_name_imports: set[str],
) -> str | None:
    if isinstance(node, ast.Name) and node.id in direct_name_imports:
        return f"{rel_str}:{node.lineno}:direct_import"
    return None


def _format_module_attr_env_local_path_offender(
    node: ast.AST,
    rel_str: str,
    module_aliases: set[str],
) -> str | None:
    if not isinstance(node, ast.Attribute) or node.attr != "ENV_LOCAL_PATH":
        return None
    if isinstance(node.value, ast.Name) and node.value.id in module_aliases:
        return f"{rel_str}:{node.lineno}:module_attr"
    return None


def _collect_env_local_path_offenders(tree: ast.AST, rel_str: str) -> list[str]:
    direct_name_imports, module_aliases = _collect_env_local_path_bindings(tree)
    offenders: list[str] = []

    for node in ast.walk(tree):
        direct_offender = _format_direct_env_local_path_offender(
            node,
            rel_str,
            direct_name_imports,
        )
        if direct_offender is not None:
            offenders.append(direct_offender)
            continue

        module_offender = _format_module_attr_env_local_path_offender(
            node,
            rel_str,
            module_aliases,
        )
        if module_offender is not None:
            offenders.append(module_offender)

    return offenders


def test_admin_dedup_api_keeps_thin_canonical_alias_contract() -> None:
    tree = _read_tree(ADMIN_DEDUP_API_PATH)
    include_calls = _collect_include_router_calls(tree)
    local_route_defs = _collect_local_route_defs(tree)

    assert _imports_canonical_router(tree)
    assert include_calls.count(("canonical_router", True)) == 1
    assert include_calls.count(("canonical_router", False)) == 1
    assert local_route_defs == []


def test_project_does_not_reintroduce_env_local_path_symbol_usage() -> None:
    offenders: list[str] = []

    for path, rel_str in _iter_project_python_files(PROJECT_ROOT):
        tree = _read_tree_or_none(path)
        if tree is None:
            continue
        offenders.extend(_collect_env_local_path_offenders(tree, rel_str))

    assert offenders == []


@pytest.mark.no_state_isolation
def test_relative_routes_base_import_of_env_local_path_is_detected() -> None:
    tree = ast.parse(
        "from .routes_base import ENV_LOCAL_PATH\nENV_LOCAL_PATH\n",
        filename="admin/demo.py",
    )

    assert _collect_env_local_path_offenders(tree, "admin/demo.py") == [
        "admin/demo.py:2:direct_import",
    ]
