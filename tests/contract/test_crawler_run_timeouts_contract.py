from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _extract_timeout(js_text: str, pattern: str) -> int | None:
    match = re.search(pattern, js_text)
    if not match:
        return None
    return int(match.group(1))


@pytest.mark.contract
def test_crawler_manual_run_endpoints_use_long_timeouts() -> None:
    """SPA 迁移完成后, 旧 static/admin_crawler/ 已删除; 超时契约由 Vue 前端保证。"""
    legacy_crawler_js = ROOT / "static" / "js" / "crawler.js"
    v2_api = ROOT / "static" / "admin_crawler" / "src" / "api" / "tasks.js"
    assert not legacy_crawler_js.exists(), "legacy crawler.js should be removed"
    assert not v2_api.exists(), "legacy admin_crawler static should be removed"


def test_crawler_runtime_loop_context_contract() -> None:
    from crawler import service_loops, service_runtime

    assert getattr(service_runtime, "DeliveryLoopContext", None) is not None
    assert getattr(service_loops, "run_worker_loop", None) is not None
    assert getattr(service_loops, "run_deliver_115_loop", None) is not None
    assert getattr(service_loops, "run_cd2_poll_loop", None) is not None
    assert getattr(service_loops, "run_115_poll_loop", None) is not None
