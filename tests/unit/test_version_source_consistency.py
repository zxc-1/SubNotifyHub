from __future__ import annotations

import json
import tomllib
from pathlib import Path

from core.version import get_version

EXPECTED_RELEASE_VERSION = "2.0.2"


def test_core_version_matches_pyproject_version(monkeypatch) -> None:
    monkeypatch.delenv("SUBNOTIFYHUB_VERSION", raising=False)
    monkeypatch.delenv("SUB_NOTIFY_HUB_VERSION", raising=False)
    monkeypatch.delenv("EMBY_NOTIFIER_VERSION", raising=False)
    monkeypatch.delenv("APP_VERSION", raising=False)

    pyproject = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))

    assert get_version() == pyproject["project"]["version"]
    assert get_version() == EXPECTED_RELEASE_VERSION


def test_frontend_package_version_matches_backend_version(monkeypatch) -> None:
    monkeypatch.delenv("SUBNOTIFYHUB_VERSION", raising=False)
    monkeypatch.delenv("SUB_NOTIFY_HUB_VERSION", raising=False)
    monkeypatch.delenv("EMBY_NOTIFIER_VERSION", raising=False)
    monkeypatch.delenv("APP_VERSION", raising=False)

    frontend_package = json.loads(Path("frontend/package.json").read_text(encoding="utf-8"))

    assert frontend_package["version"] == get_version()
    assert frontend_package["version"] == EXPECTED_RELEASE_VERSION
