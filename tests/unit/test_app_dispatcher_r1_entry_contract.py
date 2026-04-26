from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DISPATCHER_PATH = ROOT / "tg_bot/app/dispatcher.py"

EXPECTED_DISPATCHER_PUBLIC_FUNCTIONS = {
    "build_update_context",
    "process_update",
    "route_update",
}


def _module_tree() -> ast.Module:
    return ast.parse(DISPATCHER_PATH.read_text(encoding="utf-8"))


def _public_function_names() -> set[str]:
    tree = _module_tree()
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if not node.name.startswith("_")
        if not (node.name.startswith("__") and node.name.endswith("__"))
    }


def _explicit_all_exports() -> list[str]:
    tree = _module_tree()
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == "__all__":
                if not isinstance(node.value, (ast.List, ast.Tuple)):
                    raise AssertionError("dispatcher.__all__ 必须显式声明为字面量列表/元组")
                exports: list[str] = []
                for elt in node.value.elts:
                    if not isinstance(elt, ast.Constant) or not isinstance(elt.value, str):
                        raise AssertionError("dispatcher.__all__ 只能包含显式字符串字面量")
                    exports.append(elt.value)
                return exports
    raise AssertionError("dispatcher.py 缺少显式 __all__，update root public seam 仍不够显式")


def test_dispatcher_public_api_only_keeps_update_entry_root() -> None:
    assert _public_function_names() == EXPECTED_DISPATCHER_PUBLIC_FUNCTIONS


def test_dispatcher_declares_explicit_update_root_exports() -> None:
    exports = _explicit_all_exports()

    assert set(exports) == EXPECTED_DISPATCHER_PUBLIC_FUNCTIONS


def test_dispatcher_source_does_not_keep_legacy_getattr_export_surface() -> None:
    source = DISPATCHER_PATH.read_text(encoding="utf-8")

    assert "def __getattr__(name: str):" not in source
    assert "def __dir__() -> list[str]:" not in source
