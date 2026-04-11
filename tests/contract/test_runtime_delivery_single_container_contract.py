from __future__ import annotations

from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_docker_compose_default_is_single_container_all() -> None:
    compose = yaml.safe_load((PROJECT_ROOT / "docker-compose.yaml").read_text(encoding="utf-8"))
    service = compose["services"]["subnotifyhub"]

    assert (
        service["environment"]["APP_ROLE"] == "all"
    ), "docker-compose.yaml 必须把正式交付姿势固定为 single-container + APP_ROLE=all"
    assert (
        service["build"]["target"] == "runtime-browser"
    ), "docker-compose.yaml 必须继续把 runtime-browser 作为正式单容器镜像目标"


def test_split_compose_is_marked_as_historical_only() -> None:
    text = (PROJECT_ROOT / "docker-compose.split.yaml").read_text(encoding="utf-8")

    assert "历史样例" in text, "docker-compose.split.yaml 必须明确标成历史样例，避免误当正式交付姿势"
    assert (
        "不属于当前正式交付目标" in text
    ), "docker-compose.split.yaml 必须明确声明不属于当前正式交付目标"


def test_runtime_baseline_assets_exist_and_use_single_container_naming() -> None:
    runtime_baseline_script = PROJECT_ROOT / "scripts" / "runtime_baseline.py"
    runtime_baseline_doc = PROJECT_ROOT / "docs" / "runtime_baseline.md"
    missing = [str(path.relative_to(PROJECT_ROOT)) for path in (runtime_baseline_script, runtime_baseline_doc) if not path.exists()]

    assert not missing, f"单容器 runtime baseline 资产尚未落地：{', '.join(missing)}"
