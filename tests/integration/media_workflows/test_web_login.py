import os
from pathlib import Path

import pytest
from playwright.async_api import async_playwright

from tests.integration.media_workflows.test_dian115_dynamic_web import MAGNET, QUERY, detail, search, tile


def _synthetic_site(guest):
    """A fake site: the account page needs the login cookie; a guest may read public pages."""

    async def route(route):
        request = route.request
        headers = await request.all_headers()
        authenticated = "synthetic_login=ready" in headers.get("cookie", "")
        if request.url.endswith("/me"):
            if not authenticated:
                await route.fulfill(status=302, headers={"location": "/login"})
                return
            body = '<nav aria-label="个人中心"><a href="/me">面板</a></nav>'
        elif not authenticated and (not guest or request.url.endswith("/login")):
            body = "<p>请先登录</p><button onclick=\"document.cookie='synthetic_login=ready;max-age=3600;path=/;secure'\">测试登录</button>"
        elif request.url.endswith("/r/film"):
            body = detail("film")
        elif request.url.endswith("/view"):
            await route.fulfill(content_type="application/json", body='{"url":"' + MAGNET + '"}')
            return
        else:
            body = "<h1>点115 · 电影电视剧资源搜索</h1>" + search(tile("film"))
        await route.fulfill(content_type="text/html; charset=utf-8", body=body)

    return route


def _login_window(*, guest, complete):
    """What the operator does in the login window."""

    async def finish(page):
        if guest:
            await page.get_by_role("link", name="Big Buck Bunny").wait_for(state="visible")
            return True
        assert await page.get_by_text("请先登录", exact=True).is_visible()
        if complete:
            await page.get_by_role("button", name="测试登录", exact=True).click()
        return complete

    return finish


@pytest.mark.asyncio
@pytest.mark.parametrize(("complete", "guest"), [(True, False), (False, False), (True, True)], ids=["signed-in", "cancelled", "guest-on-public-page"])
async def test_manual_login_uses_search_profile_and_closes_it_before_reopen(media_client, tmp_path, monkeypatch, complete, guest):
    import cloakbrowser

    from domain.media_workflows.errors import MediaWorkflowError
    from integrations.media_workflows.search_sites import SearchSites
    from services.media_workflows.config import SearchConfig
    from services.media_workflows.search.normalizer import ResourceNormalizer
    from services.media_workflows.stores.events import wall_time_ms
    from tools.media_workflows_web_login import login
    from web_access.service import page_service

    monkeypatch.setenv("WEB_ACCESS_SESSION_ROOT", str(tmp_path / "profiles"))
    monkeypatch.setattr("web_access.executors.stealth_backends.cloak_backend._ensure_cloakbrowser_binary_ready", lambda: None)
    profiles, contexts = [], []
    async with async_playwright() as playwright:
        executable = os.environ.get("MEDIA_TEST_CHROMIUM")
        if executable is None and not Path(playwright.chromium.executable_path).exists():
            pytest.skip("Set MEDIA_TEST_CHROMIUM or install the Playwright Chromium test browser")

        async def launch(*, user_data_dir, **kwargs):
            profiles.append(user_data_dir)
            context = await playwright.chromium.launch_persistent_context(user_data_dir, executable_path=executable, headless=True)
            contexts.append(context)

            await context.route("**/*", _synthetic_site(guest))
            return context

        monkeypatch.setattr(cloakbrowser, "launch_persistent_context_async", launch)

        finish = _login_window(guest=guest, complete=complete)
        try:
            if guest:
                with pytest.raises(MediaWorkflowError) as exc:
                    await login(finish=finish, timeout_seconds=10)
                assert exc.value.code == "SEARCH_AUTH_REQUIRED"
                assert not contexts[0].pages
                assert len(profiles) >= 2 and len(set(profiles)) == 1
                return
            assert await login(finish=finish, timeout_seconds=10) is complete
            assert not contexts[0].pages
            runtime = media_client.runtime
            sources = await SearchSites(runtime.secrets, runtime.re0_account).sources(
                SearchConfig(max_keywords=1), ResourceNormalizer(runtime.secrets, owner_ref="library:default")
            )
            result = await sources["dian115"].discover(QUERY, (), wall_time_ms() + 10000)
            if complete:
                assert result.status == "success" and len(result.hits) == 1
            else:
                assert result.error_code == "SEARCH_AUTH_REQUIRED"
            assert len(profiles) >= 2 and len(set(profiles)) == 1
        finally:
            await page_service.close(clear_sessions=True)
