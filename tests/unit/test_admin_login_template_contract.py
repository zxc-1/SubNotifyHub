from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8", errors="ignore")


def test_legacy_login_template_does_not_advertise_unimplemented_remember_login() -> None:
    html = _read("templates/login.html")
    css = _read("static/css/login.css")

    assert "保持登录" not in html
    assert "remember" not in html
    assert ".remember" not in css
