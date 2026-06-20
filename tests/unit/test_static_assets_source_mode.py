from __future__ import annotations

from starlette.routing import Mount

from app import app
from core.static_assets import static_url


def test_static_url_always_returns_source_path() -> None:
    assert static_url("img/icon.png") == "/static/img/icon.png"
    assert static_url("/img/poster_placeholder.svg") == "/static/img/poster_placeholder.svg"
    assert static_url("") == "/static/"


def test_static_url_trims_whitespace_before_normalizing_slash() -> None:
    assert static_url("  /js/common.js  ") == "/static/js/common.js"


def test_static_mount_uses_no_cache_staticfiles() -> None:
    static_mount = next(route for route in app.routes if isinstance(route, Mount) and getattr(route, "path", None) == "/static")

    assert static_mount.app.__class__.__name__ == "NoCacheStaticFiles"
