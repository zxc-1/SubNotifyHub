"""Exercise re0's ordinary Chrome profile through the subscription API."""

import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from playwright.async_api import BrowserType, async_playwright
from playwright.async_api import Error as BrowserError

from domain.media_workflows.errors import MediaWorkflowError
from tests.integration.media_workflows.test_public_site_sources import _results, _submit, site_app
from tools import media_workflows_web_login

MAGNET = "magnet:?xt=urn:btih:" + "b" * 40


def test_re0_has_an_operator_command(monkeypatch, capsys):
    calls = []

    async def prepare(*, timeout_seconds):
        calls.append(timeout_seconds)
        return True

    monkeypatch.setattr(media_workflows_web_login.os, "umask", lambda _: 0)
    monkeypatch.setattr(media_workflows_web_login, "login_re0", prepare, raising=False)
    assert media_workflows_web_login.main(["re0", "--timeout", "5"]) == 0
    assert calls == [5]
    assert json.loads(capsys.readouterr().out) == {"state": "ready", "source": "re0"}


# How the search page answers in each blocked state.
_BLOCKED_SEARCH = {
    "challenge": {"status": 403, "headers": {"cf-mitigated": "challenge"}, "body": "<title>Just a moment...</title>"},
    "refresh-challenge": {
        "status": 403,
        "headers": {"cf-mitigated": "challenge", "content-type": "text/html"},
        "body": '<meta http-equiv="refresh" content="600"><main>Checking…</main>',
    },
    "shell": {"content_type": "text/html", "body": '<main aria-busy="true">Loading…<a href="/movie/film">Previous result</a></main>'},
    "login": {"status": 401, "body": "<main>请先登录<form><input type=password></form></main>"},
}


def _search_page(state):
    details = '<a href="/movie/film">Film</a><a hidden href="/movie/hidden">Hidden</a><a href="https://elsewhere.invalid/movie/blocked">External</a>'
    if state != "public":
        return f"<main>{details}</main>"
    return (
        '<main aria-busy="true"></main><script>const main = document.querySelector("main"); '
        f'function render() {{main.innerHTML = {json.dumps(details)}; main.setAttribute("aria-busy", "false");}} '
        "if (localStorage.getItem('fixture-ready')) setTimeout(render, 30); else {"
        "main.innerHTML = '<button>Show fixture results</button>'; main.querySelector('button').onclick = () => {"
        "localStorage.setItem('fixture-ready', 'yes'); render();};}</script>"
    )


def _resource_page(state):
    controls = "<button onclick=\"fetch('/unlock',{method:'POST'})\">购买</button>"
    resources = f'<a href="{MAGNET}">磁力链接</a><div class="invisible"><code>magnet:?xt=urn:btih:{"c" * 40}</code></div>'
    gate = '<p role="alert">需要支付积分</p>' if state == "restricted" else ""
    return f"<style>.invisible {{ display: none; }}</style><main><article><h2>Film.2024.2160p</h2>{gate}{controls if gate else ''}{resources}</article></main>"


def _re0_site(state, navigated):
    """A fake re0.me that records every page the browser opens."""

    async def respond(route):
        request = route.request
        parsed = urlsplit(request.url)
        assert request.method == "GET" and parsed.netloc == "re0.me", request.url
        navigated.append(parsed.path)
        if parsed.path == "/search" and state in _BLOCKED_SEARCH:
            await route.fulfill(**_BLOCKED_SEARCH[state])
            return
        if parsed.path == "/search":
            html = _search_page(state)
        elif parsed.path == "/movie/film":
            html = '<main><h1>Film</h1><a href="/resource/share">2160p</a></main>'
        else:
            assert parsed.path == "/resource/share", request.url
            html = _resource_page(state)
        await route.fulfill(content_type="text/html; charset=utf-8", body=html)

    return respond


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("state", "code", "expected_paths"),
    [
        ("public", None, ["/search", "/movie/film", "/resource/share"]),
        ("challenge", "SEARCH_WEB_CHALLENGE", ["/search"]),
        ("refresh-challenge", "SEARCH_WEB_CHALLENGE", ["/search"]),
        ("shell", "SEARCH_WEB_VISIBILITY_UNVERIFIED", ["/search"]),
        ("login", "SEARCH_AUTH_REQUIRED", ["/search"]),
        ("restricted", "SEARCH_WEB_ACCESS_RESTRICTED", ["/search", "/movie/film", "/resource/share"]),
        ("busy", "SEARCH_WEB_BROWSER_PROFILE_BUSY", []),
    ],
)
async def test_re0_profile_routes_search_and_only_reads_visible_public_details(tmp_path, monkeypatch, state, code, expected_paths):
    launch = BrowserType.launch_persistent_context
    root = tmp_path / "profiles"
    profile = root / "re0-chrome"
    monkeypatch.setenv("WEB_ACCESS_SESSION_ROOT", str(root))
    navigated = []
    launches = []
    contexts = []

    respond = _re0_site(state, navigated)

    async with async_playwright() as playwright:
        executable = os.environ.get("MEDIA_TEST_CHROMIUM")
        if executable is None and not Path(playwright.chromium.executable_path).exists():
            pytest.skip("Set MEDIA_TEST_CHROMIUM or install the Playwright Chromium test browser")
        isolated_args = ["--host-resolver-rules=MAP * ~NOTFOUND"]
        initial = await launch(playwright.chromium, profile, executable_path=executable, headless=True, args=isolated_args)
        await initial.close()

        async def open_test_chrome(self, user_data_dir, *, channel, headless, **kwargs):
            launches.append((Path(user_data_dir), channel, headless))
            if state == "busy":
                raise BrowserError("Failed to create process singleton for the profile directory: SingletonLock")
            test_context = await launch(self, user_data_dir, executable_path=executable, headless=True, args=isolated_args, **kwargs)
            contexts.append(test_context)
            await test_context.route("**/*", respond)
            return test_context

        monkeypatch.setattr(BrowserType, "launch_persistent_context", open_test_chrome)

        if state == "public":

            async def finish(page):
                await page.get_by_role("button", name="Show fixture results").click()
                await page.get_by_role("link", name="Film", exact=True).wait_for()
                return True

            assert await media_workflows_web_login.login_re0(finish=finish, timeout_seconds=5)
            assert navigated == ["/search"] and not contexts[0].pages
            navigated.clear()

            assert await media_workflows_web_login.login_re0(timeout_seconds=5)
            assert navigated == ["/search"] and not contexts[-1].pages
            navigated.clear()

        if state in {"refresh-challenge", "shell"}:

            async def confirm_window(page):
                return True

            with pytest.raises(MediaWorkflowError) as denied:
                await media_workflows_web_login.login_re0(finish=confirm_window, timeout_seconds=5)
            assert denied.value.code == code
            assert not contexts[-1].pages
            navigated.clear()

            with pytest.raises(MediaWorkflowError) as expired:
                await media_workflows_web_login.login_re0(timeout_seconds=3)
            assert expired.value.code == code
            assert navigated == ["/search"] and not contexts[-1].pages
            navigated.clear()

        static_attempts = []

        async def static_blocked(url, timeout):
            static_attempts.append(url)
            return httpx.Response(403, headers={"cf-mitigated": "challenge"})

        async with site_app(tmp_path, "web", sources=("re0",)) as (runtime, client, sub, _):
            runtime.search_sites.web_fetch = static_blocked
            job_id = await _submit(client, sub)
            result = await _results(runtime, client, job_id)
            (source,) = result["source_outcomes"]
            response = await client.get(f"/api/media/search-results/{job_id}/candidates") if state == "public" else None
            public_rows = response.json()["data"]["items"] if response else []

        assert (static_attempts, navigated, launches) == (
            [],
            expected_paths,
            [(profile, "chrome", False)] * (3 if state in {"public", "refresh-challenge", "shell"} else 1),
        )
        assert source["error_code"] == code
        assert source["user_entry_url"].startswith("https://re0.me/search?")
        assert result["counts"]["hits"] == (state == "public")
        if state == "public":
            (row,) = public_rows
            assert row["decision"] == "accepted" and row["media"]["quality"]["resolution"] == "2160p"
            assert MAGNET not in response.text
