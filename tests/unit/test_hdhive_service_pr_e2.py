from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from tg_bot.features.hdhive import service

SERVICE_PATH = Path(__file__).resolve().parents[2] / "tg_bot" / "features" / "hdhive" / "service.py"


def _http_404(path: str) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", f"https://hdhive.com{path}")
    response = httpx.Response(404, request=request, text="not found")
    return httpx.HTTPStatusError("404", request=request, response=response)


def test_try_resource_action_v2_switches_route_after_404(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    monkeypatch.setattr(service, "_iter_referer_paths", lambda slug, pan_type: ["/resource/movie/demo", "/resource/demo"])

    def _fake_action(*, slug: str, referer_path: str) -> dict[str, Any]:
        calls.append(referer_path)
        if referer_path == "/resource/movie/demo":
            raise _http_404(referer_path)
        return {"response": {"success": True, "data": {"url": "https://115.com/s/demo"}}}

    result = service._try_resource_action_v2(
        slug="demo",
        pan_type="movie",
        action_call=_fake_action,
        action_label="获取资源链接",
        success_hint="data.url",
    )

    assert result == {"url": "https://115.com/s/demo"}
    assert calls == ["/resource/movie/demo", "/resource/demo"]


def test_get_resource_url_delegates_to_shared_v2_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    marker = {"url": "https://115.com/s/demo"}

    def _fake_try(**kwargs: Any) -> dict[str, Any] | None:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(service, "_try_resource_action_v2", _fake_try)
    monkeypatch.setattr(service, "_encrypt_with_fallback", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("legacy path should not run")))

    result = service.get_resource_url("demo", "movie")

    assert result is marker
    assert seen["slug"] == "demo"
    assert seen["pan_type"] == "movie"


def test_unlock_resource_delegates_to_shared_v2_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    marker = {"full_url": "https://115.com/s/demo?password=1234"}

    def _fake_try(**kwargs: Any) -> dict[str, Any] | None:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(service, "_try_resource_action_v2", _fake_try)
    monkeypatch.setattr(service, "_encrypt_with_fallback", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("legacy path should not run")))

    result = service.unlock_resource("demo", "movie")

    assert result is marker
    assert seen["slug"] == "demo"
    assert seen["pan_type"] == "movie"


def test_hdhive_service_public_methods_use_shared_v2_helper_contract() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert "def _try_resource_action_v2(" in source
    assert "result = _try_resource_action_v2(" in source
