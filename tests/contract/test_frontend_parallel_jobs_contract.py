"""Contract: 前端 CI 拆为 fe-static / fe-e2e 两并行 job。

行为契约：
    fe-static: install → generate-types(stale 校验) → lint → typecheck → unit → build
    fe-e2e:    install → build → playwright install chromium(带浏览器缓存) → e2e

拆分目的：总时间由较慢 job 决定而非九步串行相加；e2e 保留 PR 门禁，仅并行化。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_WORKFLOW = PROJECT_ROOT / ".github/workflows/frontend.yml"


def _load_workflow() -> dict[str, Any]:
    return yaml.safe_load(FRONTEND_WORKFLOW.read_text(encoding="utf-8"))


def _job(workflow: dict[str, Any], name: str) -> dict[str, Any]:
    jobs = workflow["jobs"]
    assert name in jobs, f"缺少 job: {name}（现有: {sorted(jobs)}）"
    return jobs[name]


def _step_names(job: dict[str, Any]) -> list[str]:
    return [step.get("name", "") for step in job["steps"]]


def _step_runs(job: dict[str, Any]) -> str:
    return "\n".join(str(step.get("run", "")) for step in job["steps"])


def test_frontend_workflow_splits_into_two_parallel_jobs() -> None:
    workflow = _load_workflow()
    jobs = workflow["jobs"]
    assert set(jobs) == {"fe-static", "fe-e2e"}, f"应恰好拆为 fe-static / fe-e2e 两 job，实际: {sorted(jobs)}"


def test_fe_static_job_covers_static_pipeline() -> None:
    job = _job(_load_workflow(), "fe-static")
    runs = _step_runs(job)
    assert "pnpm install --frozen-lockfile" in runs
    assert "pnpm generate-types" in runs
    assert "git diff --exit-code src/types/api.ts" in runs, "必须保留 openapi 类型 stale 校验"
    assert "pnpm lint" in runs
    assert "pnpm typecheck" in runs
    assert "pnpm test:unit" in runs
    assert "pnpm build" in runs
    # e2e 不应留在 static job
    assert "pnpm test:e2e" not in runs, "e2e 应移到 fe-e2e job"


def test_fe_e2e_job_runs_e2e_with_playwright_cache() -> None:
    job = _job(_load_workflow(), "fe-e2e")
    runs = _step_runs(job)
    assert "pnpm install --frozen-lockfile" in runs
    assert "pnpm build" in runs, "e2e 依赖构建产物，需自带 build"
    assert "playwright install" in runs
    assert "pnpm test:e2e" in runs
    # playwright 浏览器缓存
    step_uses = [step.get("uses", "") for step in job["steps"]]
    assert any("actions/cache" in uses for uses in step_uses), "fe-e2e 应缓存 playwright 浏览器"


def test_both_jobs_share_pull_request_trigger() -> None:
    workflow = _load_workflow()
    on = workflow[True] if True in workflow else workflow["on"]
    assert "pull_request" in on, "前端门禁必须保留 pull_request 触发"
