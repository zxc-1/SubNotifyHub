from __future__ import annotations

from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_docker_compose_default_is_single_container_all() -> None:
    compose = yaml.safe_load((PROJECT_ROOT / "docker-compose.yaml").read_text(encoding="utf-8"))
    service = compose["services"]["subnotifyhub"]

    assert service["environment"]["APP_ROLE"] == "all", "docker-compose.yaml 必须把正式交付姿势固定为 single-container + APP_ROLE=all"
    assert service["build"]["target"] == "runtime-browser", "docker-compose.yaml 必须继续把 runtime-browser 作为正式单容器镜像目标"


def test_split_compose_sample_is_removed_from_current_contract() -> None:
    assert not (PROJECT_ROOT / "docker-compose.split.yaml").exists(), "历史 split compose 样例已下线，避免误当正式交付姿势"


def test_runtime_baseline_assets_exist() -> None:
    runtime_baseline_script = PROJECT_ROOT / "scripts" / "runtime_baseline.py"
    missing = [str(path.relative_to(PROJECT_ROOT)) for path in (runtime_baseline_script,) if not path.exists()]

    assert not missing, f"单容器 runtime baseline 资产尚未落地：{', '.join(missing)}"


def test_runtime_baseline_script_uses_single_container_artifact_naming() -> None:
    runtime_baseline_script = (PROJECT_ROOT / "scripts" / "runtime_baseline.py").read_text(encoding="utf-8")

    assert "runtime-single-container-all-" in runtime_baseline_script, "scripts/runtime_baseline.py 必须输出 runtime-single-container-all-<timestamp>.json"


def test_day1_baseline_script_is_scoped_as_functional_baseline_only() -> None:
    day1_script = (PROJECT_ROOT / "scripts" / "day1_baseline.py").read_text(encoding="utf-8")

    assert '"baseline_kind": "day1_functional"' in day1_script, "scripts/day1_baseline.py 必须输出 baseline_kind=day1_functional"
    assert '"posture": "single-container"' in day1_script, "scripts/day1_baseline.py 必须输出 posture=single-container"
    assert '"role": "all"' in day1_script, "scripts/day1_baseline.py 必须输出 role=all"


def test_runtime_truth_sources_use_formal_single_container_probe_and_baseline() -> None:
    compose = (PROJECT_ROOT / "docker-compose.yaml").read_text(encoding="utf-8")
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    nightly = (PROJECT_ROOT / ".github" / "workflows" / "ci-nightly.yml").read_text(encoding="utf-8")

    assert "/readyz" in compose, "docker-compose.yaml 的 healthcheck 必须切到 /readyz"
    assert "/readyz" in dockerfile, "Dockerfile 的 HEALTHCHECK 必须切到 /readyz"
    assert "scripts/runtime_baseline.py" in nightly, "ci-nightly.yml 必须执行 scripts/runtime_baseline.py"
    assert "runtime-baseline-single-container-all" in nightly, "ci-nightly.yml 必须上传 runtime-baseline-single-container-all artifact"
