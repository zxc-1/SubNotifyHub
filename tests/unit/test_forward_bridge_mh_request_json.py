from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from forward_bridge import endpoints
from forward_bridge.auth import MediaHelpLoginOutcome


@pytest.mark.asyncio
async def test_mh_request_json_ignores_notify_runtime_error_during_401_relogin(monkeypatch) -> None:
    async def _notify_raises(_event: str, _payload: dict[str, object]) -> None:
        raise RuntimeError("notify backend unavailable")

    monkeypatch.setattr(endpoints, "get_client", AsyncMock(return_value=object()))
    monkeypatch.setattr(endpoints, "mediahelp_headers", lambda with_auth=True: {})
    monkeypatch.setattr(endpoints, "mh_abs_url", lambda path: f"http://mediahelp.local{path}")
    monkeypatch.setattr(
        endpoints,
        "get_mediahelp_state",
        lambda: SimpleNamespace(login_username="demo", login_password="secret"),
    )
    monkeypatch.setattr(endpoints, "login_mediahelp_outcome", AsyncMock(return_value=MediaHelpLoginOutcome(ok=False)))
    monkeypatch.setattr(endpoints, "notify_mediahelp", _notify_raises)
    monkeypatch.setattr(
        endpoints,
        "async_request_with_retry_json",
        AsyncMock(return_value=(401, {"message": "unauthorized"}, "unauthorized")),
    )

    status, data, err, text_snip = await endpoints.mh_request_json("GET", "/api/demo")

    assert status == 401
    assert data == {"message": "unauthorized"}
    assert err == "HTTP 401"
    assert text_snip == "unauthorized"
