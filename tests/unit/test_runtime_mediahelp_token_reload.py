from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


class _Log:
    def warn(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
        return None


@pytest.mark.asyncio
async def test_apply_runtime_settings_clears_runtime_mediahelp_token_when_setting_becomes_blank(monkeypatch: pytest.MonkeyPatch) -> None:
    from forward_bridge.auth_state import MediaHelpAuthState, bind_mediahelp_state
    from services.runtime import usecases

    state = MediaHelpAuthState()
    state.set_token("stale-token", persist=False)
    bind_mediahelp_state(state)

    async def _skip_tg_polling(_app: Any, _changed_keys: list[str], *, log: Any = None) -> None:
        return None

    monkeypatch.setattr(usecases, "get_settings", lambda: SimpleNamespace(MEDIAHELP_TOKEN="", MEDIAHELP_BASE="http://mh"))
    monkeypatch.setattr(usecases, "apply_tg_polling", _skip_tg_polling)

    await usecases.apply_runtime_settings(SimpleNamespace(state=SimpleNamespace()), ["MEDIAHELP_TOKEN"], log=_Log())

    assert state.token is None
    assert state.have_token() is False
