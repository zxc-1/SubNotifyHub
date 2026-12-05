import httpx
import pytest

from domain.media_workflows.models import PlaybackTarget
from integrations.media_workflows.playback_http import PlaybackHttp
from tests.integration.media_workflows.test_playback_http import player

__all__ = ["player"]
pytestmark = pytest.mark.asyncio


async def test_managed_account_artifact_does_not_depend_on_the_recorded_cookie_revision(player):
    store = player.playback.artifacts
    db = store.db
    await db.execute(
        "INSERT INTO mw_cloud_accounts(binding_id,name,credential_source,created_at_ms,updated_at_ms) VALUES('b','Account','settings:CLOUD115_COOKIE',0,0)"
    )
    # The binding still records an earlier CLOUD115_COOKIE digest; the drive re-verifies the identity when it plays.
    await db.execute("UPDATE mw_bindings SET credential_ref='settings:CLOUD115_COOKIE:previous' WHERE binding_id='b'")
    store.current_credential_ref = lambda: "settings:CLOUD115_COOKIE:current"
    assert (await store.resolve_artifact("a")).file_id == "f"
    await db.execute("UPDATE mw_cloud_accounts SET enabled=0 WHERE binding_id='b'")
    assert await store.resolve_artifact("a") is None


@pytest.mark.parametrize(("host", "provider"), [("files.quark.cn", "quark"), ("files.uc.cn", "uc")])
async def test_provider_cookies_are_sent_only_to_the_initial_provider_origin(host, provider):
    requests = []

    async def serve(request):
        requests.append(request)
        return httpx.Response(302, headers={"location": "https://files.115.com/video"}) if len(requests) == 1 else httpx.Response(200, content=b"x")

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        proxy = PlaybackHttp(client=client)
        target = PlaybackTarget(f"https://{host}/video", {"Cookie": "fixture"}, None, True, False, provider)
        async with proxy.open("GET", target, None, {}) as response:
            assert await response.aread() == b"x"
    assert requests[0].headers["cookie"] == "fixture"
    assert "cookie" not in requests[1].headers
