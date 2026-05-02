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
    legacy_crawler_js = ROOT / "static" / "js" / "crawler.js"
    if legacy_crawler_js.exists():
        text = _read_text(legacy_crawler_js)
        run_once_pattern = r"runOnce\(\)\s*\{\s*return this\._post\('/admin/crawler/run_once', \{\}, (\d+)\);"
        run_plan_once_pattern = (
            r"runPlanOnce\(planId\)\s*\{\s*return this\._post\(`/admin/crawler/plans/\$\{encodeURIComponent\(planId\)\}/run_once`, \{\}, (\d+)\);"
        )
        run_once_timeout = _extract_timeout(text, run_once_pattern)
        run_plan_once_timeout = _extract_timeout(text, run_plan_once_pattern)
        offenders: list[str] = []
        if run_once_timeout is None or run_once_timeout < 120_000:
            offenders.append(f"{legacy_crawler_js.relative_to(ROOT)} runOnce timeout={run_once_timeout}")
        if run_plan_once_timeout is None or run_plan_once_timeout < 120_000:
            offenders.append(f"{legacy_crawler_js.relative_to(ROOT)} runPlanOnce timeout={run_plan_once_timeout}")
        assert not offenders, "crawler manual run timeouts are too short:\n" + "\n".join(offenders)
        return

    v2_api = ROOT / "static" / "admin_crawler_v2" / "src" / "api" / "tasks.js"
    text = _read_text(v2_api)
    assert "post('/tasks/run', { id })" in text


def test_crawler_runtime_loop_context_contract() -> None:
    from crawler import service_loops, service_runtime

    assert getattr(service_runtime, "DeliveryLoopContext", None) is not None
    assert getattr(service_loops, "run_worker_loop", None) is not None
    assert getattr(service_loops, "run_deliver_115_loop", None) is not None
    assert getattr(service_loops, "run_cd2_poll_loop", None) is not None
    assert getattr(service_loops, "run_115_poll_loop", None) is not None
