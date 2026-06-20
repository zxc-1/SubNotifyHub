from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_SUPPORT_PATH = ROOT / "application/usecases/share_resolver/snapshot_support.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = SNAPSHOT_SUPPORT_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


@pytest.mark.asyncio
async def test_parallel_scan_propagates_caller_cancellation(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import snapshot_support

    fast_started = asyncio.Event()

    async def _slow_fast_scan(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        fast_started.set()
        await asyncio.sleep(1)
        return {"ok": False, "reason": "late-fast"}

    async def _quick_deep1_scan(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        await asyncio.sleep(0.01)
        return {"ok": True, "best_file": {"name": "deep.mkv"}, "hint_name": "Deep Movie 2026"}

    monkeypatch.setattr(snapshot_support, "_do_fast_scan", _slow_fast_scan)
    monkeypatch.setattr(snapshot_support, "_do_deep1_scan", _quick_deep1_scan)

    task = asyncio.create_task(
        snapshot_support._run_parallel_scan(
            sc="cancel-demo",
            rc="",
            settings={
                "fast_timeout": 5.0,
                "deep1_timeout": 5.0,
                "deep1_depth": 1,
                "deep1_scans": 1,
                "deep2_timeout": 5.0,
                "deep2_depth": 1,
                "deep2_scans": 1,
            },
            trace=[],
        )
    )

    await fast_started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


def test_await_fast_scan_is_split_into_named_steps() -> None:
    source = SNAPSHOT_SUPPORT_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("_await_fast_scan")

    assert "def _fast_scan_has_best_file(" in source
    assert "async def _cancel_deep1_after_fast_strong(" in source
    assert "def _fast_scan_unknown_result(" in source
    assert "def _log_fast_scan_exception(" in source
    assert "_fast_scan_has_best_file(" in func_source
    assert "_cancel_deep1_after_fast_strong(" in func_source
    assert "_log_fast_scan_exception(" in func_source
    assert "deep1_task.cancel()" not in func_source
    assert line_count <= 28, f"_await_fast_scan 现在还有 {line_count} 行，拆分还没到位"
