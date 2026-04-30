from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_dockerfile_defines_runtime_lite_browser_and_runtime_alias() -> None:
    text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "AS runtime-lite" in text
    assert "FROM runtime-lite AS runtime-browser" in text
    assert "FROM runtime-browser AS runtime" in text


def test_dockerfile_keeps_browser_installation_out_of_runtime_lite_stage() -> None:
    text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")

    lite_start = text.index("FROM python:${PYTHON_VERSION}-slim AS runtime-lite")
    browser_start = text.index("FROM runtime-lite AS runtime-browser")
    lite_block = text[lite_start:browser_start]

    assert "python -m playwright install chromium" not in lite_block
    assert "libnss3" not in lite_block
    assert "fonts-liberation" not in lite_block

    browser_block = text[browser_start:]
    assert "python -m playwright install chromium" not in browser_block
    assert "libnss3" in browser_block
    assert "fonts-liberation" in browser_block


def test_default_compose_is_single_container_and_uses_browser_runtime() -> None:
    text = (REPO_ROOT / "docker-compose.yaml").read_text(encoding="utf-8")

    assert "subnotifyhub-worker:" not in text
    assert "target: runtime-browser" in text
    assert "APP_ROLE: all" in text


def test_optional_split_compose_is_available() -> None:
    text = (REPO_ROOT / "docker-compose.split.yaml").read_text(encoding="utf-8")

    assert "subnotifyhub-worker:" in text
    assert "target: runtime-lite" in text
    assert "target: runtime-browser" in text
    assert "APP_ROLE: api" in text
    assert "APP_ROLE: worker" in text


def test_split_compose_probe_contract_is_role_specific() -> None:
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.split.yaml").read_text(encoding="utf-8"))
    api_service = compose["services"]["subnotifyhub"]
    worker_service = compose["services"]["subnotifyhub-worker"]

    assert api_service["environment"]["APP_ROLE"] == "api"
    assert api_service["healthcheck"]["test"] == ["CMD", "curl", "-f", "http://localhost:8000/health"]
    assert worker_service["environment"]["APP_ROLE"] == "worker"
    assert worker_service["healthcheck"]["test"] == ["CMD", "curl", "-f", "http://localhost:8000/health"]


def test_compose_files_do_not_depend_on_postgres() -> None:
    base = (REPO_ROOT / "docker-compose.yaml").read_text(encoding="utf-8")
    split = (REPO_ROOT / "docker-compose.split.yaml").read_text(encoding="utf-8")

    for text in (base, split):
        assert "postgres:" not in text
        assert "sub_pg_data" not in text
        assert "5432:5432" not in text
        assert "CRAWLER_DB_PATH" in text
