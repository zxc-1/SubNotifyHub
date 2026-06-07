from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

LEGACY_FRONTEND_ARTIFACTS = [
    Path("static/css"),
    Path("static/js"),
    Path("static/prototype/dashboard-unique.html"),
    Path("static/vendor/chart.umd.min.js"),
    Path("templates/login.html"),
    Path("templates/password.html"),
]

RETAINED_FRONTEND_ARTIFACTS = [
    Path("static/img"),
    Path("templates/index.html.j2"),
]


def test_legacy_ssr_frontend_artifacts_are_removed() -> None:
    existing = [str(path) for path in LEGACY_FRONTEND_ARTIFACTS if (REPO_ROOT / path).exists()]

    assert existing == []


def test_spa_entry_and_images_remain_available() -> None:
    missing = [str(path) for path in RETAINED_FRONTEND_ARTIFACTS if not (REPO_ROOT / path).exists()]

    assert missing == []
