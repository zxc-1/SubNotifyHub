from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import admin.routes_auth as routes_auth


class _FailingSession(dict):
    def __setitem__(self, key, value) -> None:  # type: ignore[no-untyped-def]
        raise RuntimeError("session backend unavailable")


@pytest.mark.asyncio
async def test_admin_change_password_returns_success_with_reauth_hint_when_session_sync_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    changed: list[dict[str, object]] = []
    warnings: list[dict[str, object]] = []

    class _FakeUsecase:
        async def change_password(self, **kwargs) -> str:  # type: ignore[no-untyped-def]
            changed.append(dict(kwargs))
            return "new-session-version"

    class _Logger:
        def info(self, *_args, **_kwargs) -> None:
            return None

        def ok(self, *_args, **_kwargs) -> None:
            return None

        def warn_once(self, message: str, **kwargs) -> None:
            warnings.append({"message": message, **kwargs})

    request = SimpleNamespace(
        json=AsyncMock(return_value={"new_password": "new-password-123", "current_password": "old-password"}),
        session=_FailingSession({"must_change_password": False}),
    )
    monkeypatch.setattr(routes_auth, "get_admin_auth_usecase", lambda: _FakeUsecase())
    monkeypatch.setattr(routes_auth, "logger", _Logger())

    result = await routes_auth.admin_change_password(request, user="admin")

    assert result == {"ok": True, "session_synced": False, "reauth_required": True}
    assert changed == [
        {
            "new_password": "new-password-123",
            "current_password": "old-password",
            "allow_skip_current": False,
        }
    ]
    assert warnings
    assert warnings[0]["reason"] == "RuntimeError"
