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
    crun_source = _get_function_source(
        "tg_bot/features/crawler/__init__.py",
        "handle_cmd_crun",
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

    assert "return await _handlers_module().handle_cmd_crun(chat_id, user_id, chat_type, text)" in crun_source

    assert "return await _handlers_module().handle_cmd_csearch(chat_id, user_id, chat_type, text)" in csearch_source

    assert "return await _handlers_module().process_crawler_callback(cb)" in callback_source
