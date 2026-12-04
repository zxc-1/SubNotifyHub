"""管理后台登录限流：同一来源 IP 10 分钟内失败 5 次后返回 429，和 Forward/Rex 测试登录各算各的。"""

from __future__ import annotations

import asyncio
import contextlib
import logging

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from admin import routes_auth
from bootstrap.http_errors import register_exception_handlers
from core.admin_auth import hash_password, save_admin_credentials
from forward_bridge import login_guard
from settings.runtime import get_settings, reload_settings

PASSWORD = "correct-admin-password"


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextlib.contextmanager
def _capture(name: str):
    handler = _Capture()
    base = logging.getLogger(name)
    old_level, old_propagate = base.level, base.propagate
    base.addHandler(handler)
    base.setLevel(logging.DEBUG)
    base.propagate = False
    try:
        yield handler.records
    finally:
        base.removeHandler(handler)
        base.setLevel(old_level)
        base.propagate = old_propagate


@pytest.fixture(autouse=True)
def _admin_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    # 迭代次数压到下限，只是让每次校验快一点；校验逻辑本身照常走。
    monkeypatch.setenv("ADMIN_PBKDF2_ITERATIONS", "100000")
    reload_settings()
    save_admin_credentials("admin", hash_password(PASSWORD), settings=get_settings(), must_change_password=False)


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-session-secret")
    register_exception_handlers(app=app, settings=get_settings())
    app.include_router(routes_auth.router)
    return app


@contextlib.contextmanager
def _client(ip: str = "203.0.113.7"):
    with TestClient(_app(), client=(ip, 50000)) as client:
        yield client


def _login(client: TestClient, username: str = "admin", password: str = "wrong-password") -> httpx.Response:
    return client.post("/admin/login", json={"username": username, "password": password})


def _lock_warnings(records: list[logging.LogRecord]) -> list[logging.LogRecord]:
    return [r for r in records if r.levelno == logging.WARNING and "WEBHOOK_TRUSTED_PROXY_IPS" in r.getMessage()]


def test_sixth_failure_in_window_gets_429_with_retry_after_and_chinese_message() -> None:
    clock = _Clock()
    routes_auth.reset_admin_login_limiter(clock=clock)
    with _client() as client:
        assert [_login(client).status_code for _ in range(5)] == [401] * 5

        clock.now += 30
        locked = _login(client, password=PASSWORD)

    assert locked.status_code == 429
    assert locked.headers["Retry-After"] == "570"
    body = locked.json()
    assert body["success"] is False
    assert body["data"] is None
    assert body["error"]["code"] == "LOGIN_RATE_LIMITED"
    assert body["error"]["message"] == "登录失败次数过多，请 10 分钟后再试。"


def test_wrong_username_counts_as_a_failure() -> None:
    with _client() as client:
        assert [_login(client, username="intruder").status_code for _ in range(5)] == [401] * 5
        assert _login(client, password=PASSWORD).status_code == 429


def test_empty_fields_are_rejected_with_400_and_not_counted() -> None:
    with _client() as client:
        statuses = [_login(client, password="").status_code for _ in range(5)]
        statuses += [_login(client, username=" ").status_code for _ in range(5)]
        assert statuses == [400] * 10
        assert _login(client).status_code == 401
        assert _login(client, password=PASSWORD).status_code == 200


def test_success_clears_previous_failures() -> None:
    with _client() as client:
        assert [_login(client).status_code for _ in range(4)] == [401] * 4
        assert _login(client, password=PASSWORD).status_code == 200
        assert [_login(client).status_code for _ in range(5)] == [401] * 5
        assert _login(client).status_code == 429


def test_lock_is_per_source_ip() -> None:
    with _client("203.0.113.7") as client:
        for _ in range(5):
            _login(client)
        assert _login(client, password=PASSWORD).status_code == 429
    with _client("198.51.100.2") as other:
        assert _login(other, password=PASSWORD).status_code == 200


def test_lock_expires_when_the_oldest_failure_leaves_the_window() -> None:
    clock = _Clock()
    routes_auth.reset_admin_login_limiter(clock=clock)
    with _client() as client:
        for _ in range(5):
            _login(client)

        clock.now += 599
        locked = _login(client, password=PASSWORD)
        assert locked.headers["Retry-After"] == "1"
        assert locked.json()["error"]["message"] == "登录失败次数过多，请 1 分钟后再试。"

        clock.now += 1
        assert _login(client, password=PASSWORD).status_code == 200


def test_forward_lock_does_not_block_admin_login_and_vice_versa() -> None:
    ip = "203.0.113.7"
    guard = login_guard.get_login_guard()
    for _ in range(5):
        guard.record_failure(ip)
    assert guard.retry_after(ip) > 0

    with _client(ip) as client:
        assert _login(client, password=PASSWORD).status_code == 200

    login_guard.reset_login_guard()
    with _client(ip) as client:
        for _ in range(5):
            _login(client)
        assert _login(client, password=PASSWORD).status_code == 429
    assert login_guard.get_login_guard().retry_after(ip) == 0


def test_server_side_errors_are_not_counted(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "missing-admin.json"))
    reload_settings()
    with _client() as client:
        assert [_login(client, password=PASSWORD).status_code for _ in range(6)] == [500] * 6

    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.txt"))
    reload_settings()
    with _client() as client:
        assert _login(client, password=PASSWORD).status_code == 200


BROKEN_CREDENTIAL_FILES = {
    "invalid_json": "{not json",
    "not_an_object": '["admin"]',
    "missing_hash": '{"username": "admin"}',
    "unrecognized_hash": '{"username": "admin", "password_hash": "plaintext-password"}',
}


@pytest.mark.parametrize("content", BROKEN_CREDENTIAL_FILES.values(), ids=BROKEN_CREDENTIAL_FILES.keys())
def test_broken_credentials_file_is_a_server_error_and_not_counted(content: str) -> None:
    path = get_settings().ADMIN_PASSWORD_FILE
    with open(path, encoding="utf-8") as f:
        good = f.read()
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)

    with _client() as client:
        responses = [_login(client, password=PASSWORD) for _ in range(6)]

    assert [r.status_code for r in responses] == [500] * 6
    error = responses[0].json()["error"]
    assert error["code"] == "ADMIN_CREDENTIALS_INVALID"
    assert "不算登录失败" in error["message"] and "ADMIN_PASSWORD_FILE" in error["message"]
    # 不对外暴露凭据文件路径（日志里有）
    assert str(path) not in responses[0].text

    # 文件修好后立刻能登录：之前那几次没被当成登录失败
    with open(path, "w", encoding="utf-8") as f:
        f.write(good)
    with _client() as client:
        assert _login(client, password=PASSWORD).status_code == 200


@pytest.mark.parametrize(
    "hashed,supported",
    [
        ("pbkdf2_sha256$100000$" + "ab" * 16 + "$" + "cd" * 32, True),
        ("ab" * 32, True),
        ("pbkdf2_sha256$100000$zz$cd", False),
        ("pbkdf2_sha256$100000$abcd", False),
        ("pbkdf2_sha256$0$abcd$abcd", False),
        ("pbkdf2_sha256$１００$abcd$abcd", False),
        ("pbkdf2_sha256$100000$$abcd", False),
        ("plaintext-password", False),
        ("", False),
    ],
)
def test_supported_hash_formats(hashed: str, supported: bool) -> None:
    from core.admin_auth import is_supported_hash

    assert is_supported_hash(hashed) is supported


def test_concurrent_guesses_reach_the_password_check_at_most_five_times(monkeypatch: pytest.MonkeyPatch) -> None:
    usecase = routes_auth.get_admin_auth_usecase()
    real_login = usecase.login
    calls: list[str] = []

    async def scenario() -> list[int]:
        gate = asyncio.Event()

        async def gated_login(*, username: str, password: str):
            calls.append(username)
            await gate.wait()
            return await real_login(username=username, password=password)

        monkeypatch.setattr(usecase, "login", gated_login)
        monkeypatch.setattr(routes_auth, "get_admin_auth_usecase", lambda: usecase)
        transport = httpx.ASGITransport(app=_app(), client=("203.0.113.7", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://admin.test") as client:
            tasks = [asyncio.create_task(client.post("/admin/login", json={"username": "admin", "password": "wrong"})) for _ in range(10)]
            for _ in range(50):
                await asyncio.sleep(0)
            gate.set()
            responses = await asyncio.gather(*tasks)
        return sorted(response.status_code for response in responses)

    assert asyncio.run(scenario()) == [401] * 5 + [429] * 5
    assert len(calls) == 5


def test_lockout_is_logged_once_with_proxy_hint() -> None:
    with _capture("emby_notifier.admin") as records, _client() as client:
        for _ in range(4):
            _login(client)
        assert _lock_warnings(records) == []
        _login(client)
        _login(client)
        _login(client)

    warnings = _lock_warnings(records)
    assert len(warnings) == 1
    assert "429" in warnings[0].getMessage()
