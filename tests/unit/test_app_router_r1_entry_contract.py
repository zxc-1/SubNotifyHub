from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUTER_PATH = ROOT / "tg_bot/app/router.py"

EXPECTED_ROUTER_PUBLIC_FUNCTIONS = {
    "build_share_route_trace",
    "build_url_handlers",
    "dispatch_and_consume_urls",
    "handle_plain_text",
    "handle_url_sets",
    "resolve_telegra_and_normalize_url_sets",
    "spawn_bg_task",
    "summarize_action_types",
}


def _module_tree() -> ast.Module:
    return ast.parse(ROUTER_PATH.read_text(encoding="utf-8"))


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
                    raise AssertionError("router.__all__ 必须显式声明为字面量列表/元组")
                exports: list[str] = []
                for elt in node.value.elts:
                    if not isinstance(elt, ast.Constant) or not isinstance(elt.value, str):
                        raise AssertionError("router.__all__ 只能包含显式字符串字面量")
                    exports.append(elt.value)
                return exports
    raise AssertionError("router.py 缺少显式 __all__，入口 root public seam 仍不够显式")


def test_router_public_api_only_keeps_r1_entry_seams() -> None:
    assert _public_function_names() == EXPECTED_ROUTER_PUBLIC_FUNCTIONS


def test_router_declares_explicit_r1_public_exports() -> None:
    exports = _explicit_all_exports()

    assert set(exports) == EXPECTED_ROUTER_PUBLIC_FUNCTIONS
    assert "TgProgressMessage" not in exports


def test_router_source_does_not_expand_into_r2_or_r4_files() -> None:
    source = ROUTER_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.__init__")' not in source
    assert 'import_module("tg_bot.common.parser_share")' not in source
