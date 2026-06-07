from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
CODEX_ARTIFACTS = ROOT_DIR / ".codex-artifacts"


def test_solution_a_rollout_artifacts_are_not_committed() -> None:
    assert not CODEX_ARTIFACTS.exists(), ".codex-artifacts 已下线，不应再提交本地 rollout 交付产物"
