from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def _get_function_source(relative_path: str, function_name: str) -> str:
    source = _read_source(relative_path)
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment
    raise AssertionError(f"函数不存在: {relative_path}::{function_name}")


def test_crawler_package_exports_use_dynamic_module_delegates() -> None:
    source = _read_source("tg_bot/features/crawler/__init__.py")

    assert "from .handlers import (" not in source
    assert "from . import handlers" not in source

    cdeliver_source = _get_function_source(
        "tg_bot/features/crawler/__init__.py",
        "handle_cmd_cdeliver",
    )
    crawler_source = _get_function_source(
        "tg_bot/features/crawler/__init__.py",
        "handle_cmd_crawler",
    )
    csearch_source = _get_function_source(
        "tg_bot/features/crawler/__init__.py",
        "handle_cmd_csearch",
    )
    callback_source = _get_function_source(
        "tg_bot/features/crawler/__init__.py",
        "process_crawler_callback",
    )

    assert 'import_module("tg_bot.features.crawler.handlers")' in source
    assert "return await _handlers_module().handle_cmd_cdeliver(chat_id, user_id, chat_type, text)" in cdeliver_source

    assert "return await _handlers_module().handle_cmd_crawler(chat_id, user_id, chat_type, text)" in crawler_source

    assert "return await _handlers_module().handle_cmd_csearch(chat_id, user_id, chat_type, text)" in csearch_source

    assert "return await _handlers_module().process_crawler_callback(cb)" in callback_source
    assert "handle_cmd_crun" not in source


def test_crawler_package_register_commands_does_not_register_crun() -> None:
    import tg_bot.features.crawler as crawler_feature

    calls: list[list[str]] = []

    class Registry:
        def add(self, names, fn):  # type: ignore[no-untyped-def]
            del fn
            calls.append([str(name) for name in names])

    crawler_feature.register_commands(
        Registry(),  # type: ignore[arg-type]
        chat_id=1,
        user_id=2,
        chat_type="private",
        args=[],
        arg_text="",
    )

    flat = [name for names in calls for name in names]
    assert flat == ["crawler", "csearch", "cdeliver"]
    assert "crun" not in flat


def test_crawler_package_type_stub_does_not_export_crun() -> None:
    stub_source = _read_source("tg_bot/features/crawler/__init__.pyi")

    assert "handle_cmd_crun" not in stub_source
