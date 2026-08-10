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


def test_hdhive_handlers_use_runtime_service_and_views_modules() -> None:
    source = _read_source("tg_bot/features/hdhive/handlers.py")
    handler_source = _get_function_source(
        "tg_bot/features/hdhive/handlers.py",
        "handle_hdhive_link_result",
    )

    assert "from .service import fetch_main_page" not in source
    assert "from .views import build_main_menu" not in source
    assert "from . import service" not in source
    assert "from . import views" not in source
    assert 'import_module("tg_bot.features.hdhive.service")' in source
    assert 'import_module("tg_bot.features.hdhive.views")' in source
    assert "_service_module()" in handler_source
    assert "_views_module()" in handler_source
    assert "service.fetch_main_page" in handler_source
    assert "views.build_main_menu" in handler_source


def test_hdhive_callbacks_use_runtime_service_and_views_modules() -> None:
    source = _read_source("tg_bot/features/hdhive/callbacks.py")
    result_source = _get_function_source(
        "tg_bot/features/hdhive/callbacks.py",
        "_handle_resource_result",
    )
    fetch_job_source = _get_function_source(
        "tg_bot/features/hdhive/callbacks.py",
        "_hdhive_fetch_job",
    )
    callback_source = _get_function_source(
        "tg_bot/features/hdhive/callbacks.py",
        "process_hdhive_callback",
    )

    assert "from .service import build_full_url, get_resource_url, is_115_url, unlock_resource" not in source
    assert "from .views import (" not in source
    assert "from . import service" not in source
    assert "from . import views" not in source
    assert 'import_module("tg_bot.features.hdhive.service")' in source
    assert 'import_module("tg_bot.features.hdhive.views")' in source

    assert "_service_module()" in result_source
    assert "_views_module()" in result_source
    assert "service.is_115_url" in result_source
    assert "views.build_115_auto_message" in result_source
    assert "views.build_result_message" in result_source

    assert "_service_module()" in fetch_job_source
    assert "_views_module()" in fetch_job_source
    assert "service.unlock_resource" in fetch_job_source
    assert "service.get_resource_url" in fetch_job_source
    assert "service.build_full_url" in fetch_job_source
    assert "service.is_115_url" in fetch_job_source
    assert "views.build_115_auto_message" in fetch_job_source
    assert "views.build_result_message" in fetch_job_source

    assert "_views_module()" in callback_source
    assert "views.build_main_menu" in callback_source
    assert "views.build_pan_menu" in callback_source
    assert "views.build_unlock_confirm" in callback_source
