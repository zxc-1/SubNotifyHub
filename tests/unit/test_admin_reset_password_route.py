from __future__ import annotations

from types import SimpleNamespace

import pytest

import admin.routes_auth as routes_auth


class _FailingSession(dict):
    def __setitem__(self, key, value) -> None:  # type: ignore[no-untyped-def]
        raise RuntimeError("session backend unavailable")


@pytest.mark.asyncio
async def test_reset_password_returns_reauth_hint_when_session_version_sync_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_calls = 0
    warnings: list[dict[str, object]] = []

    class _FakeUsecase:
        async def reset_password(self):  # type: ignore[no-untyped-def]
            nonlocal reset_calls
            reset_calls += 1
            return SimpleNamespace(new_password="generated-password", session_version="new-session-version")

    class _Logger:
        def info(self, *_args, **_kwargs) -> None:
            return None

        def ok(self, *_args, **_kwargs) -> None:
            return None

        def warn_once(self, message: str, **kwargs) -> None:
            warnings.append({"message": message, **kwargs})

    request = SimpleNamespace(session=_FailingSession({"must_change_password": False}))
    monkeypatch.setattr(routes_auth, "get_admin_auth_usecase", lambda: _FakeUsecase())
    monkeypatch.setattr(routes_auth, "logger", _Logger())

    result = await routes_auth.admin_reset_password(request, user="admin")

    assert result == {
        "ok": True,
        "new_password": "generated-password",
        "session_synced": False,
        "reauth_required": True,
    }
    assert reset_calls == 1
    assert warnings
    assert warnings[0]["reason"] == "RuntimeError"
