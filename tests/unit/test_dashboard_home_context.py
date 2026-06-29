from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.pages.view_models import FeaturedPickVM

pytestmark = pytest.mark.asyncio


async def test_dashboard_home_context_does_not_wait_for_stats_or_services(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services.pages import view_models

    async def _recent(**_kwargs):
        return {"recent_items": [], "poster_wall_urls": ["/poster_cache/a.jpg"], "push_items": []}

    async def _watch(**_kwargs):
        return {"watching_items": []}

    async def _discovery(**_kwargs):
        return {"featured_pick": FeaturedPickVM(name="快速首页", desc="只加载首页字段")}

    async def _forbidden_stats(**_kwargs):
        raise AssertionError("home context must not call stats loader")

    async def _forbidden_services(**_kwargs):
        raise AssertionError("home context must not call service loader")

    monkeypatch.setattr("services.pages.dashboard_recent_loader.load_dashboard_recent_context", _recent)
    monkeypatch.setattr("services.pages.dashboard_watch_loader.load_dashboard_watch_context", _watch)
    monkeypatch.setattr("services.pages.dashboard_discovery_loader.load_dashboard_discovery_context", _discovery)
    monkeypatch.setattr(view_models, "_load_dashboard_stats_context", _forbidden_stats)
    monkeypatch.setattr("services.pages.dashboard_service_loader.load_dashboard_service_context", _forbidden_services)

    ctx = await view_models.build_dashboard_home_context(
        is_authed=True,
        app=SimpleNamespace(state=SimpleNamespace()),
        cur_settings=SimpleNamespace(),
        store=None,
        recent_total=0,
    )

    assert ctx.featured_pick.name == "快速首页"
    assert ctx.poster_wall_urls == ["/poster_cache/a.jpg"]
