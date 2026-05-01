from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
PR_A2_PLAN = ROOT_DIR / "docs/superpowers/plans/2026-04-02-solution-a-shared-degraded-semantics.md"
CODEX_ARTIFACTS = ROOT_DIR / ".codex-artifacts"


def _section_between(text: str, start: str, end: str) -> str:
    start_index = text.index(start)
    end_index = text.index(end, start_index)
    return text[start_index:end_index]


def test_pr_a2_task4_steps_are_fully_checked() -> None:
    plan_text = PR_A2_PLAN.read_text(encoding="utf-8")
    task_section = _section_between(plan_text, "### Task 4", "## Review Loop")

    assert "- [ ]" not in task_section
    assert task_section.count("- [x]") == 5


def test_solution_a_rollout_artifacts_are_not_committed() -> None:
    assert not CODEX_ARTIFACTS.exists(), ".codex-artifacts 已下线，不应再提交本地 rollout 交付产物"
