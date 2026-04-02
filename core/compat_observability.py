"""Deprecated compatibility shim observability helpers.

这些 helper 必须保持 fail-safe：兼容观测失败不能反向影响 shim 导入。
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any

_LOGGER_NAME = "emby_notifier.compat"


def _get_logger():
    from core.logging import get_biz_logger_adapter

    return get_biz_logger_adapter(_LOGGER_NAME)


def _normalize_filename(filename: str | None) -> str | None:
    if not filename:
        return None
    if filename.startswith("<"):
        return filename
    try:
        return str(Path(filename).resolve())
    except OSError:
        return filename


def _is_importlib_frame(module_name: str, filename: str | None) -> bool:
    if module_name.startswith("importlib"):
        return True
    if module_name in {"runpy", "warnings"}:
        return True
    if not filename:
        return False
    return filename.startswith("<frozen importlib") or "/importlib/" in filename


def _find_import_caller(shim_module: str) -> dict[str, Any]:
    helper_file = _normalize_filename(__file__)
    shim_tail = f"{shim_module.replace('.', '/')}.py"
    frame = inspect.currentframe()
    if frame is None:
        return {
            "caller_module": "<unknown>",
            "caller_file": None,
            "caller_line": None,
        }

    frame = frame.f_back
    try:
        while frame is not None:
            module_name = str(frame.f_globals.get("__name__", ""))
            filename = _normalize_filename(frame.f_code.co_filename)
            line_no = frame.f_lineno

            if helper_file and filename == helper_file:
                frame = frame.f_back
                continue
            if module_name == shim_module:
                frame = frame.f_back
                continue
            if filename and filename.endswith(shim_tail):
                frame = frame.f_back
                continue
            if _is_importlib_frame(module_name, filename):
                frame = frame.f_back
                continue

            return {
                "caller_module": module_name or "<unknown>",
                "caller_file": filename,
                "caller_line": line_no,
            }
    finally:
        del frame

    return {
        "caller_module": "<unknown>",
        "caller_file": None,
        "caller_line": None,
    }


def record_deprecated_shim_import(
    *,
    shim_module: str,
    canonical_target: str,
    extra: dict[str, Any] | None = None,
) -> None:
    """记录 deprecated shim import 命中，供兼容退场评估使用。"""

    payload: dict[str, Any] = {
        "事件": "deprecated_shim_import_hit",
        "shim_module": shim_module,
        "canonical_target": canonical_target,
    }
    payload.update(_find_import_caller(shim_module))
    if extra:
        payload.update(extra)

    caller_file = str(payload.get("caller_file") or "<unknown>")
    caller_line = int(payload.get("caller_line") or 0)
    key = f"deprecated-shim-import:{shim_module}:{caller_file}:{caller_line}"

    try:
        _get_logger().warn_once(
            f"⚠️ 兼容 shim 导入命中：{shim_module} 仍被导入。建议：请迁移到 {canonical_target}，并结合日志字段定位调用来源。",
            key=key,
            **payload,
        )
    except Exception:
        return None
