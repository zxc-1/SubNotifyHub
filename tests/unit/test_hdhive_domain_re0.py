"""HDHive 换到 re0.me：旧 hdhive.com 链接照样认，但一律换成现在的域名再请求；登录页认不出来时不发账号密码。

12-05 hdhive.com 变成在售的停放页：登录 Cookie 没有域名限制，带着它请求旧域名就是把登录态交给域名持有方；
登录在拿不到 token 时还会换指纹重试十几次，每次都带着账号密码。
"""

from __future__ import annotations

import ast
import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from tg_bot.common import url_patterns

LOGIN_URL = "https://re0.me/login"
CLOUDFLARE_HTML = (
    "<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>"
    '<script src="/cdn-cgi/challenge-platform/h/g/orchestrate/chl_page/v1?ray=0"></script></body></html>'
)
PARKED_HTML = '<!DOCTYPE html><html><head><script>window.onload=function(){window.location.href="/lander"}</script></head></html>'
LOGIN_HTML = '<html><head><script src="/_next/static/chunks/main-app-5685ed3d84b8e8b7.js" async=""></script></head><body>登录</body></html>'


# --- 链接识别与改写 ---


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("看这个 https://hdhive.com/tv/abc-123 ", "https://re0.me/tv/abc-123"),
        ("https://www.hdhive.com/movie/xyz", "https://re0.me/movie/xyz"),
        ("http://HDHIVE.com/tv/abc", "https://re0.me/tv/abc"),
        ("<a href='https://re0.me/tv/abc-123'>x</a>", "https://re0.me/tv/abc-123"),
        ("https://www.re0.me/movie/xyz", "https://re0.me/movie/xyz"),
    ],
)
def test_extract_hdhive_url_rewrites_legacy_domain_to_re0(text: str, expected: str) -> None:
    assert url_patterns.extract_hdhive_url(text) == expected


@pytest.mark.parametrize(
    "text",
    ["https://hdhive.com.evil.example/tv/abc", "https://example.com/tv/abc", "https://re0.me/user/dashboard", ""],
)
def test_extract_hdhive_url_ignores_other_hosts_and_pages(text: str) -> None:
    assert url_patterns.extract_hdhive_url(text) is None


def test_is_hdhive_url_accepts_both_domains_only_for_whole_detail_urls() -> None:
    assert url_patterns.is_hdhive_url("https://re0.me/tv/abc")
    assert url_patterns.is_hdhive_url("https://hdhive.com/movie/abc")
    assert not url_patterns.is_hdhive_url("看 https://re0.me/tv/abc")
    assert not url_patterns.is_hdhive_url("https://example.com/tv/abc")


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("http://hdhive.com/resource/115/abc?x=1", "https://re0.me/resource/115/abc?x=1"),
        ("https://user:pw@www.hdhive.com:443/tv/abc", "https://re0.me/tv/abc"),
        ("https://re0.me/security-check?challenge=1", "https://re0.me/security-check?challenge=1"),
        ("https://example.com/tv/abc", None),
        ("ftp://hdhive.com/tv/abc", None),
        ("not a url", None),
    ],
)
def test_canonical_hdhive_url(url: str, expected: str | None) -> None:
    assert url_patterns.canonical_hdhive_url(url) == expected


def test_hdhive_requests_use_re0_base_url() -> None:
    from tg_bot.features.hdhive import constants

    assert constants.HDHIVE_BASE_URL == "https://re0.me"
    assert constants.HDHIVE_GO_API_URL == "https://re0.me/go-api"


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                ids.add(id(first.value))
    return ids


def test_hdhive_feature_code_has_no_hardcoded_legacy_domain() -> None:
    """停放的 hdhive.com 只用来认旧链接（tg_bot/common/url_patterns.py），HDHive 功能代码里不能再写死它。"""

    offenders: list[str] = []
    for path in sorted(Path("tg_bot/features/hdhive").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                if "hdhive.com" in node.value.lower():
                    offenders.append(f"{path}:{node.lineno}")
    assert offenders == []


# --- 页面请求只往 HDHive 发登录 Cookie ---


def test_fetch_page_requests_legacy_links_on_re0(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import client

    requested: list[str] = []

    class _Session:
        def get(self, url: str) -> httpx.Response:
            requested.append(url)
            return httpx.Response(200, text="<html></html>", request=httpx.Request("GET", url))

    @contextmanager
    def _session():
        yield _Session()

    monkeypatch.setattr(client, "_get_session_or_raise", _session)

    client.fetch_page("https://hdhive.com/tv/abc")

    assert requested == ["https://re0.me/tv/abc"]


def test_fetch_page_refuses_other_hosts_before_opening_a_session(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import client

    def _no_session():
        raise AssertionError("不该带着登录 Cookie 去别的网站")

    monkeypatch.setattr(client, "_get_session_or_raise", _no_session)

    with pytest.raises(ValueError, match="不是 HDHive"):
        client.fetch_page("https://example.com/tv/abc")
    with pytest.raises(ValueError) as caught:
        client.fetch_page("https://someone:pw-in-link-9x@example.com/tv/abc")
    assert "example.com" in str(caught.value)
    assert "pw-in-link-9x" not in str(caught.value)


def test_fetch_main_page_reports_challenge_on_re0_for_legacy_links(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import service

    html = '<script>self.__next_f.push([1,"38:E{\\"digest\\":\\"NEXT_REDIRECT;replace;/security-check?challenge=t;307;\\"}\\n"])</script>'
    requested: list[str] = []

    def _fetch(url: str) -> SimpleNamespace:
        requested.append(url)
        return SimpleNamespace(text=html)

    monkeypatch.setattr(service, "fetch_page", _fetch)

    with pytest.raises(service.HDHiveSecurityChallengeRequired) as caught:
        service.fetch_main_page("https://hdhive.com/tv/example")

    assert requested == ["https://re0.me/tv/example"]
    assert caught.value.page_url == "https://re0.me/tv/example"


@pytest.mark.asyncio
async def test_handler_rewrites_legacy_link_before_fetching_and_in_the_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import handlers, service, views

    fetched: list[str] = []
    created: dict[str, Any] = {}
    edits: list[dict[str, Any]] = []

    class _SessionManager:
        def create(self, scope: str, **kwargs: Any) -> None:
            created.update({"scope": scope, **kwargs})

    async def _fetch(_fetch_func: Any, *, url: str) -> Exception:
        fetched.append(url)
        return service.HDHiveSecurityChallengeRequired(page_url=url, challenge_path="/security-check")

    async def _progress(*_args: Any, **_kwargs: Any) -> int:
        return 77

    async def _edit(chat_id: int, message_id: int, text: str, **kwargs: Any) -> None:
        edits.append({"text": text, "reply_markup": kwargs.get("reply_markup")})

    monkeypatch.setattr(handlers, "have_credentials", lambda: True)
    monkeypatch.setattr(handlers, "_service_module", lambda: service)
    monkeypatch.setattr(handlers, "_views_module", lambda: views)
    monkeypatch.setattr(handlers, "_ensure_hdhive_progress_message", _progress)
    monkeypatch.setattr(handlers, "_fetch_hdhive_page", _fetch)
    monkeypatch.setattr(handlers, "SESSION_MANAGER", _SessionManager())
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _edit)

    status = await handlers.handle_hdhive_link_result(chat_id=11, user_id=22, chat_type="private", url="https://hdhive.com/tv/example")

    assert status is handlers.HDHiveHandleStatus.ACTION_REQUIRED
    assert fetched == ["https://re0.me/tv/example"]
    assert created["data"]["retry_url"] == "https://re0.me/tv/example"
    button_urls = [button["url"] for row in edits[0]["reply_markup"]["inline_keyboard"] for button in row if "url" in button]
    assert button_urls == ["https://re0.me/tv/example"]


# --- 登录页认不出来时不发账号密码 ---


class _Calls:
    def __init__(self) -> None:
        self.gets: list[str] = []
        self.posts: list[str] = []


def _login_client(page: httpx.Response | Exception, calls: _Calls) -> type:
    class _Client:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def __enter__(self) -> "_Client":
            return self

        def __exit__(self, *_exc: Any) -> None:
            return None

        def get(self, url: str, **_kwargs: Any) -> httpx.Response:
            calls.gets.append(url)
            if isinstance(page, Exception):
                raise page
            return page

        def post(self, url: str, **kwargs: Any) -> httpx.Response:
            calls.posts.append(str(kwargs.get("content") or ""))
            return httpx.Response(200, headers={"content-type": "text/x-component"}, text="0:{}", request=httpx.Request("POST", url))

    return _Client


def _page(status: int, text: str, **headers: str) -> httpx.Response:
    return httpx.Response(status, headers={"content-type": "text/html", **headers}, text=text, request=httpx.Request("GET", LOGIN_URL))


@pytest.fixture
def login_auth(monkeypatch: pytest.MonkeyPatch):
    from tg_bot.features.hdhive import auth

    settings = SimpleNamespace(HDHIVE_TOKEN_COOKIE_NAME="token", HDHIVE_LOGIN_TIMEOUT_SEC=8.0, HDHIVE_LOGIN_ACTION_ID_OVERRIDE="test-action")
    monkeypatch.setattr(auth, "get_settings", lambda: settings)
    monkeypatch.setattr(auth, "get_last_good_login_fingerprint", lambda: None)
    monkeypatch.setattr(auth, "get_login_action_id", lambda *, force_refresh: "test-action")
    monkeypatch.setattr(auth, "set_last_good_login_fingerprint", lambda _fingerprint: None)
    monkeypatch.setattr(auth, "invalidate_login_action_id_cache", lambda: None)
    monkeypatch.setattr(auth, "_login_block_reason", "")
    return auth


@pytest.mark.parametrize(
    ("page", "reason_part"),
    [
        pytest.param(_page(403, CLOUDFLARE_HTML, **{"cf-mitigated": "challenge"}), "Cloudflare 人机验证", id="cloudflare-challenge"),
        pytest.param(_page(503, CLOUDFLARE_HTML), "Cloudflare 人机验证", id="cloudflare-challenge-without-header"),
        pytest.param(_page(200, PARKED_HTML), "不是 HDHive 的登录页", id="parked-domain"),
        pytest.param(_page(502, "Bad Gateway"), "HTTP 502", id="error-status"),
        pytest.param(httpx.ConnectError("[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred"), "ConnectError", id="unreachable"),
    ],
)
def test_login_sends_no_credentials_when_login_page_is_not_hdhive(
    login_auth: Any,
    monkeypatch: pytest.MonkeyPatch,
    page: httpx.Response | Exception,
    reason_part: str,
) -> None:
    calls = _Calls()
    monkeypatch.setattr(login_auth.httpx, "Client", _login_client(page, calls))

    result = login_auth._do_login_with_bind_token("probe-user", "probe-pass-gz", redirect_path="/user/dashboard")

    assert result == (None, {}, "")
    assert calls.posts == []
    # 换指纹只影响登录请求本身；登录页认不出来时整次登录直接结束，不再一轮轮重试
    assert len(calls.gets) == 1
    assert reason_part in login_auth.login_block_reason()


def test_login_page_check_logs_reason_without_traceback(login_auth: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    failures: list[tuple[str, dict[str, Any]]] = []

    class _Biz:
        def fail(self, message: str, **kwargs: Any) -> None:
            failures.append((message, kwargs))

        def __getattr__(self, _name: str) -> Any:
            return lambda *_args, **_kwargs: None

    calls = _Calls()
    monkeypatch.setattr(login_auth.httpx, "Client", _login_client(httpx.ConnectError("[SSL: UNEXPECTED_EOF_WHILE_READING] EOF"), calls))
    monkeypatch.setattr(login_auth, "biz", _Biz())

    login_auth._do_login_with_bind_token("probe-user", "probe-pass-gz", redirect_path="/")

    assert len(failures) == 1
    message, fields = failures[0]
    assert "没有发登录请求" in message
    assert fields["错误类型"] == "ConnectError"
    assert "UNEXPECTED_EOF_WHILE_READING" in fields["错误"]
    assert "exc_info" not in fields and "exc" not in fields
    assert "probe-pass-gz" not in json.dumps(fields, ensure_ascii=False, default=str)


def test_login_still_posts_credentials_to_the_real_next_login_page(login_auth: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _Calls()
    monkeypatch.setattr(login_auth.httpx, "Client", _login_client(_page(200, LOGIN_HTML), calls))

    login_auth._do_login_with_bind_token("probe-user", "probe-pass-gz", redirect_path="/")

    assert calls.posts
    assert json.loads(calls.posts[0])[0]["username"] == "probe-user"
    assert login_auth.login_block_reason() == ""


def test_session_error_tells_user_why_login_was_not_sent(login_auth: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import client

    calls = _Calls()
    monkeypatch.setattr(login_auth.httpx, "Client", _login_client(_page(403, CLOUDFLARE_HTML, **{"cf-mitigated": "challenge"}), calls))
    monkeypatch.setattr(login_auth, "_get_credentials", lambda: ("probe-user", "probe-pass-gz"))
    login_auth.clear_token()

    with pytest.raises(RuntimeError) as caught:
        with client._get_session_or_raise():
            pass

    message = str(caught.value)
    assert "Cloudflare 人机验证" in message
    assert "没有发登录请求" in message
    assert calls.posts == []
