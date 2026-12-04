"""保存 HDHive 账号列表后，TG 解锁要用新的第一个账号登录。

TG 解锁登录一次后把令牌缓存在进程里（tg_bot/features/hdhive/auth.py），令牌有效期内不再读账号列表；
以前保存账号列表后要重启服务，解锁才会换成新账号。
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest

from tg_bot.features.hdhive import auth

pytestmark = pytest.mark.asyncio


class _Log:
    def warn(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
        return None


@pytest.fixture
def usecases(monkeypatch: pytest.MonkeyPatch):
    from services.runtime import usecases as module

    async def _noop(*_args: Any, **_kwargs: Any) -> None:
        return None

    for name in ("apply_tg_polling", "apply_tg_webhook", "_sync_mediahelp_token", "_rebuild_netdisk_rapid_if_needed"):
        monkeypatch.setattr(module, name, _noop)
    monkeypatch.setattr(module, "get_settings", lambda: SimpleNamespace())
    return module


@pytest.fixture
def logins(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple[str, str]] = []

    def _fake_login(username: str, password: str, **_kwargs: Any) -> tuple[str, dict[str, str]]:
        calls.append((username, password))
        return f"token-of-{username}", {}

    # 旧账号登录得到的令牌还有 10 天才过期
    auth._cached_token = "token-of-old"
    auth._cached_exp = time.time() + 10 * 86400
    monkeypatch.setattr(auth, "_get_credentials", lambda: ("new", "new-pass"))
    monkeypatch.setattr(auth, "_do_login", _fake_login)
    monkeypatch.setattr(auth, "_parse_jwt_exp", lambda _token: time.time() + 10 * 86400)
    yield calls
    auth.clear_token()


async def test_saving_accounts_makes_unlock_log_in_with_new_account(usecases, logins) -> None:
    result = await usecases.apply_runtime_settings(SimpleNamespace(state=SimpleNamespace()), ["HDHIVE_ACCOUNTS"], log=_Log())

    assert result.ok is True
    assert auth.get_token() == "token-of-new"
    assert logins == [("new", "new-pass")]


async def test_unrelated_save_keeps_cached_unlock_token(usecases, logins) -> None:
    await usecases.apply_runtime_settings(SimpleNamespace(state=SimpleNamespace()), ["EMBY_BASE_URL"], log=_Log())

    assert auth.get_token() == "token-of-old"
    assert logins == []
