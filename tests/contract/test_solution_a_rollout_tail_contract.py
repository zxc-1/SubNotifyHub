from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[2]
PR_A2_PLAN = (
    ROOT_DIR
    / "docs/superpowers/plans/2026-04-02-solution-a-shared-degraded-semantics.md"
)
PR_DRAFT = ROOT_DIR / ".codex-artifacts/solution-a-rollout-finish-pr.md"
REFRESH_SCRIPT = ROOT_DIR / ".codex-artifacts/refresh-solution-a-rollout-artifacts.sh"
IMPORT_SCRIPT = ROOT_DIR / ".codex-artifacts/import-solution-a-rollout-finish.sh"
PUSH_SCRIPT = ROOT_DIR / ".codex-artifacts/push-solution-a-rollout-finish.sh"
DELIVERY_DOC = ROOT_DIR / ".codex-artifacts/DELIVERY.md"


def _section_between(text: str, start: str, end: str) -> str:
    start_index = text.index(start)
    end_index = text.index(end, start_index)
    return text[start_index:end_index]


def test_pr_a2_task4_steps_are_fully_checked() -> None:
    plan_text = PR_A2_PLAN.read_text(encoding="utf-8")
    task_section = _section_between(plan_text, "### Task 4", "## Review Loop")

    assert "- [ ]" not in task_section
    assert task_section.count("- [x]") == 5


def test_solution_a_pr_draft_uses_generic_remote_guidance() -> None:
    draft_text = PR_DRAFT.read_text(encoding="utf-8")

    assert "当前仓库尚未配置 `origin`" not in draft_text
    assert "如果仓库还没配置 `origin`" in draft_text


def test_refresh_script_bundles_head_directly() -> None:
    script_text = REFRESH_SCRIPT.read_text(encoding="utf-8")

    assert 'git branch -f "${BRANCH}" HEAD' not in script_text
    assert 'git bundle create "${BUNDLE_FILE}" HEAD' in script_text


def test_import_script_fetches_head_into_local_import_branch() -> None:
    script_text = IMPORT_SCRIPT.read_text(encoding="utf-8")

    assert 'git fetch "${BUNDLE_PATH}" HEAD' in script_text
    assert 'git switch -C "${IMPORT_BRANCH}" FETCH_HEAD' in script_text
    assert 'codex/solution-a-rollout-finish' not in script_text


def test_push_script_pushes_current_branch_instead_of_rollout_alias() -> None:
    script_text = PUSH_SCRIPT.read_text(encoding="utf-8")

    assert 'CURRENT_BRANCH="$(git rev-parse --abbrev-ref HEAD)"' in script_text
    assert 'git push -u origin "${CURRENT_BRANCH}"' in script_text
    assert 'codex/solution-a-rollout-finish' not in script_text


def test_delivery_artifacts_doc_no_longer_requires_rollout_alias_branch() -> None:
    delivery_text = DELIVERY_DOC.read_text(encoding="utf-8")
    draft_text = PR_DRAFT.read_text(encoding="utf-8")

    assert "codex/solution-a-rollout-finish" not in delivery_text
    assert "codex/solution-a-rollout-finish" not in draft_text
    assert "当前分支" in delivery_text
    assert "当前分支" in draft_text
