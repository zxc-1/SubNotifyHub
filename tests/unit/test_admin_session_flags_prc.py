from __future__ import annotations

from types import SimpleNamespace

import pytest

from admin import _spa_html, routes_auth, routes_pages, routes_session


@pytest.mark.asyncio
async def test_change_password_treats_false_string_session_flag_as_false(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class _Usecase:
        async def change_password(self, *, new_password: str, current_password: str, allow_skip_current: bool) -> None:
            captured["allow_skip_current"] = allow_skip_current

    async def _json() -> dict[str, str]:
        return {"new_password": "new-password"}

    request = SimpleNamespace(
        session={"must_change_password": "false"},
        json=_json,
    )
    monkeypatch.setattr(routes_auth, "get_admin_auth_usecase", lambda: _Usecase())

    await routes_auth.admin_change_password(request, user="admin")

    assert captured["allow_skip_current"] is False


@pytest.mark.asyncio
async def test_admin_session_treats_false_string_session_flag_as_false(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class _Usecase:
        async def session_probe(self, *, current_flag: bool) -> bool:
            captured["current_flag"] = current_flag
            return current_flag

    request = SimpleNamespace(session={"must_change_password": "false"})
    monkeypatch.setattr(routes_session, "get_admin_auth_usecase", lambda: _Usecase())

    result = await routes_session.admin_session(request, user="admin")

    assert captured["current_flag"] is False
    assert result["must_change_password"] is False


def test_render_spa_html_treats_false_string_session_flag_as_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_spa_html, "_resolve_entry", lambda: ("assets/app.js", None))
    monkeypatch.setattr(_spa_html._routes_base, "get_app_info", lambda _request: {})
    monkeypatch.setattr(
        _spa_html,
        "templates",
        SimpleNamespace(TemplateResponse=lambda _request, _template, context: context),
    )
    request = SimpleNamespace(session={"admin_logged_in": "admin", "must_change_password": "false"})

    context = _spa_html.render_spa_html(request)

    assert context["app_config"]["must_change_password"] is False


def test_admin_page_redirects_when_admin_logged_in_is_false_string(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, object] = {}

    def _redirect_login():
        calls["redirect"] = True
        return "redirect-login"

    def _render_spa_html(_request):
        calls["rendered"] = True
        return "spa"

    monkeypatch.setattr(routes_pages, "_redirect_login", _redirect_login)
    monkeypatch.setattr(routes_pages, "render_spa_html", _render_spa_html)

    handler = routes_pages._home_handler("后台首页")
    request = SimpleNamespace(session={"admin_logged_in": "false"})

    import asyncio

    result = asyncio.run(handler(request))

    assert result == "redirect-login"
    assert calls == {"redirect": True}
