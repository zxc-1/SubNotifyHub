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


def test_cloud115_package_exports_use_dynamic_module_delegates() -> None:
    offline_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "handle_cloud115_offline",
    )
    offdir_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "start_offdir_picker",
    )
    qr_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "handle_cloud115_qrcode_login",
    )
    cmd_dir_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "handle_cmd_dir",
    )
    cmd_queue_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "handle_cmd_queue",
    )

    assert "from . import handlers" not in offline_source
    assert "from tg_bot.features.cloud115.offline_submit import handle_cloud115_offline as _handle_cloud115_offline" in offline_source
    assert "return await _handle_cloud115_offline(" in offline_source
    assert "_service_module()" not in offline_source

    assert "from . import views" not in offdir_source
    assert "from tg_bot.features.cloud115.offdir_picker import start_offdir_picker as _start_offdir_picker" in offdir_source
    assert "return await _start_offdir_picker(" in offdir_source

    assert "from . import qr_login" not in qr_source
    assert "from tg_bot.features.cloud115.qr_login import handle_cloud115_qrcode_login as _handle_cloud115_qrcode_login" in qr_source
    assert "return await _handle_cloud115_qrcode_login(" in qr_source

    assert "from . import handlers" not in cmd_dir_source
    assert "return await _handle_cmd_dir(chat_id, user_id)" in cmd_dir_source

    assert "from . import handlers" not in cmd_queue_source
    assert "return await _handle_cmd_queue(chat_id)" in cmd_queue_source
