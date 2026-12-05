"""Prepare the browser profile used by native Point115 or re0 search."""

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from playwright.async_api import Error as BrowserError

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.dian115_web_search import dian115_page_request, open_dian115_page, verify_dian115_account
from integrations.media_workflows.re0_web_search import open_re0_page, re0_browser_profile, verify_re0_public_page
from services.media_workflows.search.site_links import public_search_url
from web_access.executors.manager import ExecutorManager
from web_access.runtime_profile import build_stealth_profile
from web_access.service import page_service
from web_access.sessions import SessionManager


async def _finish_login(page: Any, *, prompt: str = "请在新开的浏览器窗口完成登录，然后回到此终端按 Enter。") -> bool:
    print(prompt, flush=True)
    loop = asyncio.get_running_loop()
    finished = loop.create_future()

    def entered():
        if not finished.done():
            finished.set_result(bool(sys.stdin.readline()))

    loop.add_reader(sys.stdin.fileno(), entered)
    try:
        return await finished
    finally:
        loop.remove_reader(sys.stdin.fileno())


async def login(*, finish: Callable[[Any], Awaitable[bool]] = _finish_login, timeout_seconds: float = 600) -> bool:
    request = dian115_page_request(public_search_url("dian115", "Big Buck Bunny"), min(timeout_seconds, 30))
    runtime = {**page_service.gateway.base_ctx, "browser_headless": False}
    policy = page_service.gateway.policy_resolver.resolve_policy(request)
    profile = build_stealth_profile(request=request, policy=policy, base_ctx=runtime, backend_name="cloakbrowser")
    sessions = SessionManager()
    try:
        async with asyncio.timeout(timeout_seconds):
            session = await sessions.get_async(
                request.session_key,
                "stealth",
                backend_name="cloakbrowser",
                state={"runtime_ctx": runtime, "stealth_profile": profile["config_overrides"], "profile_dir": profile["profile_dir"]},
            )
            # Keep the local browser open while the operator completes its login page.
            await ExecutorManager(base_ctx=runtime).run("stealth", request, session, policy)
            client = sessions.get_session_client(request.session_key, backend_name="cloakbrowser")
            if not isinstance(client, dict) or client.get("context") is None:
                raise MediaWorkflowError("SEARCH_WEB_NETWORK_UNAVAILABLE", "Point115 browser session is unavailable")
            page = await client["context"].new_page()
            await page.goto(request.url, wait_until="domcontentloaded", timeout=request.timeout_ms)
            completed = await finish(page)
    finally:
        await sessions.close_all()
    if not completed:
        return False
    try:
        timeout = min(timeout_seconds, 30)
        async with open_dian115_page(request.url, timeout) as page:
            await verify_dian115_account(page, timeout)
            return True
    finally:
        await page_service.close(clear_sessions=True)


@dataclass
class _Re0LoginState:
    """Latest main-frame navigation and the last site gate seen while waiting for the operator."""

    navigation: Any = None
    pending: MediaWorkflowError | None = None


async def _wait_for_re0_page(page: Any, state: _Re0LoginState, finish: Callable[[Any], Awaitable[bool]] | None) -> bool:
    while not page.is_closed():
        observed = state.navigation
        headers = observed.headers if observed else {}
        try:
            await verify_re0_public_page(page, observed.status if observed else None, headers.get("content-type", ""), headers.get("cf-mitigated", ""))
            if observed is state.navigation:
                return True
        except MediaWorkflowError as exc:
            if finish is not None or exc.code not in {"SEARCH_WEB_CHALLENGE", "SEARCH_AUTH_REQUIRED", "SEARCH_WEB_VISIBILITY_UNVERIFIED"}:
                raise
            state.pending = exc
        except BrowserError as exc:
            if page.is_closed():
                return False
            if "execution context was destroyed" not in str(exc).lower():
                raise
        await asyncio.sleep(0.5)
    return False


async def login_re0(*, finish: Callable[[Any], Awaitable[bool]] | None = None, timeout_seconds: float = 600) -> bool:
    profile = re0_browser_profile()
    if profile is None:
        raise MediaWorkflowError("SEARCH_WEB_BROWSER_PROFILE_REQUIRED", "Set WEB_ACCESS_SESSION_ROOT to the dedicated browser session directory")
    profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    timeout = min(timeout_seconds, 30)
    deadline = asyncio.timeout(timeout_seconds)
    state = _Re0LoginState()
    try:
        async with deadline, open_re0_page(profile, timeout) as page:

            def record_navigation(response):
                if response.request.is_navigation_request() and response.frame == page.main_frame:
                    state.navigation = response

            page.on("response", record_navigation)
            await page.goto(public_search_url("re0", "Big Buck Bunny"), wait_until="domcontentloaded", timeout=int(timeout * 1000))
            if finish is not None and not await finish(page):
                return False
            return await _wait_for_re0_page(page, state, finish)
    except TimeoutError:
        if deadline.expired() and state.pending is not None:
            raise state.pending from None
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, epilog="re0 requires WEB_ACCESS_SESSION_ROOT in both this command and the search worker.")
    parser.add_argument("source", choices=("dian115", "re0"))
    parser.add_argument("--timeout", type=float, default=600, help="Seconds allowed for the browser login")
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    os.umask(0o077)
    try:
        prepare = login_re0 if args.source == "re0" else login
        completed = asyncio.run(prepare(timeout_seconds=args.timeout))
    except MediaWorkflowError as exc:
        print(json.dumps({"state": "failed", "code": exc.code}))
        return 1
    except (BrowserError, OSError, TimeoutError, KeyboardInterrupt) as exc:
        print(json.dumps({"state": "failed", "code": type(exc).__name__}))
        return 1
    print(json.dumps({"state": "ready" if completed else "cancelled", "source": args.source}))
    return 0 if completed else 1


if __name__ == "__main__":
    raise SystemExit(main())
