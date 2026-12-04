from __future__ import annotations

from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock

import pytest

from forward_bridge import routes
from forward_bridge.auth import MediaHelpLoginOutcome

Login = Callable[[str, str], Awaitable["bool | MediaHelpLoginOutcome"]]


def patch_mediahelp_login(monkeypatch: pytest.MonkeyPatch, login: Login, *, save: Callable[..., Awaitable[None]] | None = None) -> AsyncMock:
    """测试登录走 routes.request_mediahelp_login + routes.save_mediahelp_login；用假登录（通常是 AsyncMock）替掉 MediaHelp 那一侧。

    login 返回 True/False 表示 MediaHelp 接受/拒绝了账号密码，也可以直接返回 MediaHelpLoginOutcome（如连不上）。
    只有 handler 决定保存时才调用 save(username, password)（保存 token 和凭据的副作用）；返回记录保存调用的 AsyncMock。
    """
    saver = AsyncMock(side_effect=save)

    async def request(username: str, password: str) -> MediaHelpLoginOutcome:
        result = await login(username, password)
        if isinstance(result, MediaHelpLoginOutcome):
            return result
        return MediaHelpLoginOutcome(ok=bool(result), token="fake-mediahelp-token" if result else "")

    async def store(outcome: MediaHelpLoginOutcome, username: str, password: str) -> MediaHelpLoginOutcome:
        await saver(username, password)
        return outcome

    monkeypatch.setattr(routes, "request_mediahelp_login", request)
    monkeypatch.setattr(routes, "save_mediahelp_login", store)
    return saver


__all__ = ["patch_mediahelp_login"]
