from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_get_http_client_rebuilds_when_default_timeout_changes() -> None:
    from core.http import clients
    from settings.all import Settings
    from settings.runtime import set_settings

    await clients.close_http_client()
    try:
        set_settings(Settings(_env_file=None, TIMEOUT_HTTP_DEFAULT=1.0))
        first = await clients.get_http_client()

        set_settings(Settings(_env_file=None, TIMEOUT_HTTP_DEFAULT=2.0))
        second = await clients.get_http_client()

        assert second is not first
        assert first.is_closed is True
        assert second.timeout.read == pytest.approx(2.0)
    finally:
        await clients.close_http_client()
        set_settings(None)
