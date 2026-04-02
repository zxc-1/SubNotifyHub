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


def test_account_package_exports_use_dynamic_module_delegates() -> None:
    source = _read_source("tg_bot/features/account/__init__.py")

    assert "from .callbacks import ACC_CB_PREFIX, process_account_callback" not in source
    assert "from .handlers import send_account_panel" not in source
    assert "from .views import mediahelp_need_config_or_relogin_msg" not in source
    assert "from . import callbacks" not in source
    assert "from . import handlers" not in source
    assert "from . import views" not in source
    assert "from . import service" not in source
    assert 'import_module("tg_bot.features.account.callbacks")' in source
    assert 'import_module("tg_bot.features.account.handlers")' in source
    assert 'import_module("tg_bot.features.account.views")' in source
    assert 'import_module("tg_bot.features.account.service")' not in source

    callback_source = _get_function_source(
        "tg_bot/features/account/__init__.py",
        "process_account_callback",
    )
    panel_source = _get_function_source(
        "tg_bot/features/account/__init__.py",
        "send_account_panel",
    )
    relogin_source = _get_function_source(
        "tg_bot/features/account/__init__.py",
        "mediahelp_need_config_or_relogin_msg",
    )

    assert "_callbacks_module()" in callback_source
    assert "return await _callbacks_module().process_account_callback(cb)" in callback_source

    assert "_handlers_module()" in panel_source
    assert "return await _handlers_module().send_account_panel(" in panel_source

    assert "_views_module()" in relogin_source
    assert "return _views_module().mediahelp_need_config_or_relogin_msg()" in relogin_source
