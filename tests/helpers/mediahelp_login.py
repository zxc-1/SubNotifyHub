from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest

from forward_bridge import routes
from forward_bridge.auth import MediaHelpLoginOutcome


def patch_mediahelp_login(monkeypatch: pytest.MonkeyPatch, login: Callable[[str, str], Awaitable[bool]]) -> None:
    """测试登录走 routes.login_mediahelp_outcome；用只回成败的假登录（通常是 AsyncMock）替掉 MediaHelp 那一侧。

    假登录返回 True/False 分别表示 MediaHelp 接受/拒绝了账号密码，原来对它的 await 断言照常可用。
    """

    async def outcome(username: str, password: str) -> MediaHelpLoginOutcome:
        return MediaHelpLoginOutcome(ok=bool(await login(username, password)))

    monkeypatch.setattr(routes, "login_mediahelp_outcome", outcome)


__all__ = ["patch_mediahelp_login"]
