from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_dockerfile_defines_runtime_lite_browser_and_runtime_alias() -> None:
    text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "AS runtime-lite" in text
    assert "FROM runtime-lite AS runtime-browser" in text
    assert "FROM runtime-browser AS runtime" in text


def test_dockerfile_builds_frontend_assets_inside_image() -> None:
    text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "AS frontend-builder" in text
    frontend_stage = text.split("FROM node:${NODE_VERSION}-slim AS frontend-builder", 1)[1].split("FROM python:${PYTHON_VERSION}-slim AS builder", 1)[0]
    assert "ARG PNPM_VERSION" in frontend_stage
    assert "corepack enable" in text
    assert "pnpm install --frozen-lockfile" in text
    assert "pnpm build" in text
    assert "COPY --from=frontend-builder" in text
    assert "/app/frontend/dist" in text


def test_dockerignore_excludes_frontend_local_build_artifacts() -> None:
    ignored = {
        line.strip() for line in (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")
    }

    assert "frontend/node_modules/" in ignored
    assert "frontend/dist/" in ignored
    assert "frontend/test-results/" in ignored


def test_dockerignore_excludes_local_runtime_and_worktree_data() -> None:
    ignored = {
        line.strip() for line in (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")
    }

    assert "data/" in ignored
    assert ".worktrees/" in ignored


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


def test_entrypoint_leaves_proxy_headers_to_the_app() -> None:
    # 来源 IP 只按配置页的可信代理（WEBHOOK_TRUSTED_PROXY_IPS）解析；uvicorn 自己再按 X-Forwarded-For 改写一次会绕过它
    text = (REPO_ROOT / "docker-entrypoint.sh").read_text(encoding="utf-8")
    launch = next(line for line in text.splitlines() if "python -m uvicorn" in line)

    assert "--no-proxy-headers" in launch


def test_default_compose_is_single_container_and_uses_browser_runtime() -> None:
    text = (REPO_ROOT / "docker-compose.yaml").read_text(encoding="utf-8")

    assert "subnotifyhub-worker:" not in text
    assert "target: runtime-browser" in text
    assert "APP_ROLE: all" in text


def test_optional_split_compose_is_no_longer_committed() -> None:
    assert not (REPO_ROOT / "docker-compose.split.yaml").exists()


def test_compose_files_do_not_depend_on_postgres() -> None:
    base = (REPO_ROOT / "docker-compose.yaml").read_text(encoding="utf-8")

    assert "postgres:" not in base
    assert "sub_pg_data" not in base
    assert "5432:5432" not in base
    assert "CRAWLER_DB_PATH" in base
