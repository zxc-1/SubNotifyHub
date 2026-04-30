from __future__ import annotations

from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_docker_compose_default_is_single_container_all() -> None:
    compose = yaml.safe_load((PROJECT_ROOT / "docker-compose.yaml").read_text(encoding="utf-8"))
    service = compose["services"]["subnotifyhub"]

    assert service["environment"]["APP_ROLE"] == "all", "docker-compose.yaml 必须把正式交付姿势固定为 single-container + APP_ROLE=all"
    assert service["build"]["target"] == "runtime-browser", "docker-compose.yaml 必须继续把 runtime-browser 作为正式单容器镜像目标"


def test_split_compose_is_marked_as_historical_only() -> None:
    text = (PROJECT_ROOT / "docker-compose.split.yaml").read_text(encoding="utf-8")

    assert "历史样例" in text, "docker-compose.split.yaml 必须明确标成历史样例，避免误当正式交付姿势"
    assert "不属于当前正式交付目标" in text, "docker-compose.split.yaml 必须明确声明不属于当前正式交付目标"


def test_runtime_baseline_assets_exist() -> None:
    runtime_baseline_script = PROJECT_ROOT / "scripts" / "runtime_baseline.py"
    runtime_baseline_doc = PROJECT_ROOT / "docs" / "runtime_baseline.md"
    missing = [str(path.relative_to(PROJECT_ROOT)) for path in (runtime_baseline_script, runtime_baseline_doc) if not path.exists()]

    assert not missing, f"单容器 runtime baseline 资产尚未落地：{', '.join(missing)}"


def test_runtime_baseline_doc_and_script_use_single_container_artifact_naming() -> None:
    runtime_baseline_doc = (PROJECT_ROOT / "docs" / "runtime_baseline.md").read_text(encoding="utf-8")
    runtime_baseline_script = (PROJECT_ROOT / "scripts" / "runtime_baseline.py").read_text(encoding="utf-8")

    assert "runtime-single-container-all-" in runtime_baseline_doc, "docs/runtime_baseline.md 必须锁定 runtime-single-container-all-<timestamp>.json 命名"
    assert "runtime-single-container-all-" in runtime_baseline_script, "scripts/runtime_baseline.py 必须输出 runtime-single-container-all-<timestamp>.json"
    assert "single-container + all" in runtime_baseline_doc, "docs/runtime_baseline.md 必须明确 runtime baseline 只服务 single-container + all"


def test_day1_baseline_is_scoped_as_functional_baseline_only() -> None:
    day1_doc = (PROJECT_ROOT / "docs" / "day1_baseline.md").read_text(encoding="utf-8")
    day1_script = (PROJECT_ROOT / "scripts" / "day1_baseline.py").read_text(encoding="utf-8")

    assert "功能基线" in day1_doc, "docs/day1_baseline.md 必须明确自己是功能基线"
    assert "不是 runtime baseline" in day1_doc, "docs/day1_baseline.md 必须明确自己不是 runtime baseline"
    assert "docs/runtime_baseline.md" in day1_doc, "docs/day1_baseline.md 必须链接到 runtime baseline 文档"
    assert '"baseline_kind": "day1_functional"' in day1_script, "scripts/day1_baseline.py 必须输出 baseline_kind=day1_functional"
    assert '"posture": "single-container"' in day1_script, "scripts/day1_baseline.py 必须输出 posture=single-container"
    assert '"role": "all"' in day1_script, "scripts/day1_baseline.py 必须输出 role=all"


def test_runtime_truth_sources_use_formal_single_container_probe_and_baseline() -> None:
    compose = (PROJECT_ROOT / "docker-compose.yaml").read_text(encoding="utf-8")
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    nightly = (PROJECT_ROOT / ".github" / "workflows" / "ci-nightly.yml").read_text(encoding="utf-8")
    docs = (PROJECT_ROOT / "docs" / "docker-build.md").read_text(encoding="utf-8")

    assert "/readyz" in compose, "docker-compose.yaml 的 healthcheck 必须切到 /readyz"
    assert "/readyz" in dockerfile, "Dockerfile 的 HEALTHCHECK 必须切到 /readyz"
    assert "scripts/runtime_baseline.py" in nightly, "ci-nightly.yml 必须执行 scripts/runtime_baseline.py"
    assert "runtime-baseline-single-container-all" in nightly, "ci-nightly.yml 必须上传 runtime-baseline-single-container-all artifact"
    assert "runtime baseline" in docs.lower(), "docs/docker-build.md 必须说明 runtime baseline 执行方式"
    assert "runtime-baseline-single-container-all" in docs, "docs/docker-build.md 必须说明 nightly baseline artifact 名称"


def test_docker_build_doc_publishes_app_role_probe_matrix() -> None:
    docs = (PROJECT_ROOT / "docs" / "docker-build.md").read_text(encoding="utf-8")

    required = [
        "APP_ROLE",
        "all",
        "api",
        "worker",
        "/readyz",
        "/health",
        "兼容聚合视图",
        "worker 最小健康检查",
        "docker-compose.split.yaml",
    ]
    missing = [marker for marker in required if marker not in docs]
    assert missing == []
