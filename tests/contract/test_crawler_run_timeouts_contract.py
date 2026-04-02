from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _manifest() -> dict[str, str]:
    manifest_path = ROOT / "static" / "asset-manifest.json"
    if not manifest_path.exists():
        raise AssertionError("asset-manifest.json missing. Run scripts/build_asset_manifest.py before CI/package.")
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def _extract_timeout(js_text: str, pattern: str) -> int | None:
    match = re.search(pattern, js_text)
    if not match:
        return None
    return int(match.group(1))


@pytest.mark.contract
def test_crawler_manual_run_endpoints_use_long_timeouts() -> None:
    manifest = _manifest()
    crawler_bundle = ROOT / "static" / manifest["js/crawler.js"]
    targets = [
        ROOT / "static" / "js" / "crawler.js",
        crawler_bundle,
    ]

    run_once_pattern = r"runOnce\(\)\s*\{\s*return this\._post\('/admin/crawler/run_once', \{\}, (\d+)\);"
    run_plan_once_pattern = (
        r"runPlanOnce\(planId\)\s*\{\s*return this\._post\(`/admin/crawler/plans/\$\{encodeURIComponent\(planId\)\}/run_once`, \{\}, (\d+)\);"
    )

    offenders: list[str] = []
    for path in targets:
        text = _read_text(path)
        run_once_timeout = _extract_timeout(text, run_once_pattern)
        run_plan_once_timeout = _extract_timeout(text, run_plan_once_pattern)

        if run_once_timeout is None or run_once_timeout < 120_000:
            offenders.append(f"{path.relative_to(ROOT)} runOnce timeout={run_once_timeout}")
        if run_plan_once_timeout is None or run_plan_once_timeout < 120_000:
            offenders.append(f"{path.relative_to(ROOT)} runPlanOnce timeout={run_plan_once_timeout}")

    assert not offenders, "crawler manual run timeouts are too short:\n" + "\n".join(offenders)


def test_crawler_runtime_loop_context_contract() -> None:
    from crawler import service_loops, service_runtime

    assert getattr(service_runtime, "DeliveryLoopContext", None) is not None
    assert getattr(service_loops, "run_worker_loop", None) is not None
    assert getattr(service_loops, "run_deliver_115_loop", None) is not None
    assert getattr(service_loops, "run_cd2_poll_loop", None) is not None
    assert getattr(service_loops, "run_115_poll_loop", None) is not None
