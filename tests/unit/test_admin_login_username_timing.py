"""管理后台登录：用户名错时也跑一遍同样代价的 PBKDF2，耗时区分不出「用户名错」和「密码错」。

不靠计时（不稳），数 PBKDF2 的调用：用户名错和密码错都应该跑一次、参数（算法、迭代次数、盐长度）相同。
"""

from __future__ import annotations

import contextlib
import hashlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from admin import routes_auth
from bootstrap.http_errors import register_exception_handlers
from core import admin_auth
from core.admin_auth import hash_password, save_admin_credentials, verify_password
from settings.runtime import get_settings, reload_settings

PASSWORD = "correct-admin-password"


@pytest.fixture(autouse=True)
def _admin_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_PBKDF2_ITERATIONS", "100000")
    reload_settings()
    save_admin_credentials("admin", hash_password(PASSWORD), settings=get_settings(), must_change_password=False)


@pytest.fixture
def pbkdf2_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int, int]]:
    calls: list[tuple[str, int, int]] = []
    real = hashlib.pbkdf2_hmac

    def spy(name: str, password: bytes, salt: bytes, iterations: int, *args, **kwargs) -> bytes:
        calls.append((name, iterations, len(salt)))
        return real(name, password, salt, iterations, *args, **kwargs)

    monkeypatch.setattr(admin_auth.hashlib, "pbkdf2_hmac", spy)
    return calls


@contextlib.contextmanager
def _client():
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-session-secret")
    register_exception_handlers(app=app, settings=get_settings())
    app.include_router(routes_auth.router)
    with TestClient(app, client=("203.0.113.7", 50000)) as client:
        yield client


def _pbkdf2_for(pbkdf2_calls: list, username: str, password: str) -> list[tuple[str, int, int]]:
    pbkdf2_calls.clear()
    with _client() as client:
        assert client.post("/admin/login", json={"username": username, "password": password}).status_code == 401
    return list(pbkdf2_calls)


def test_wrong_username_runs_the_same_pbkdf2_as_a_wrong_password(pbkdf2_calls: list) -> None:
    wrong_password = _pbkdf2_for(pbkdf2_calls, "admin", "wrong-password")
    wrong_username = _pbkdf2_for(pbkdf2_calls, "intruder", "wrong-password")

    assert wrong_password == [("sha256", 100000, 16)]
    assert wrong_username == wrong_password


def test_fake_hash_follows_the_stored_iterations_not_the_current_setting(pbkdf2_calls: list, monkeypatch: pytest.MonkeyPatch) -> None:
    # 凭据是按 100000 次存的；之后把设置改成 150000，假哈希也得按存下来的 100000 次算，否则耗时又不一样了
    monkeypatch.setenv("ADMIN_PBKDF2_ITERATIONS", "150000")
    reload_settings()

    wrong_password = _pbkdf2_for(pbkdf2_calls, "admin", "wrong-password")
    wrong_username = _pbkdf2_for(pbkdf2_calls, "intruder", "wrong-password")

    assert wrong_password == [("sha256", 100000, 16)]
    assert wrong_username == wrong_password


def test_right_username_and_password_still_logs_in() -> None:
    with _client() as client:
        assert client.post("/admin/login", json={"username": "admin", "password": PASSWORD}).status_code == 200


@pytest.mark.parametrize("stored", ["pbkdf2", "legacy"])
def test_fake_hash_has_the_same_scheme_and_never_matches(stored: str) -> None:
    from core.admin_auth import dummy_hash_like

    real = hash_password(PASSWORD) if stored == "pbkdf2" else "ab" * 32
    fake = dummy_hash_like(real)

    if stored == "pbkdf2":
        assert fake.split("$")[:2] == real.split("$")[:2]
        assert [len(part) for part in fake.split("$")] == [len(part) for part in real.split("$")]
    else:
        assert len(fake) == len(real) == 64
    assert fake != real
    assert verify_password(PASSWORD, fake) is False
