import logging

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import PlaybackTarget


def test_bound_headers_and_ua_constrain_redirects():
    from services.media_workflows.strm.playback import select_playback_mode

    target = PlaybackTarget("https://cdn.115.com/media", {}, None, True, True)
    assert select_playback_mode(target, "auto", True) == "stream"
    public = PlaybackTarget(target.url, {}, None, False, False)
    assert select_playback_mode(public, "auto", True) == "redirect"
    assert select_playback_mode(public, "proxy", True) == "stream"
    bound = PlaybackTarget(target.url, {"User-Agent": "A"}, None, False, True)
    assert select_playback_mode(bound, "auto", False) == "stream"
    for restricted in [target, PlaybackTarget(target.url, {"Authorization": "secret"}, None, False, False)]:
        with pytest.raises(MediaWorkflowError) as err:
            select_playback_mode(restricted, "redirect", True)
        assert err.value.code == "PLAYBACK_UNAVAILABLE"


def test_uvicorn_access_log_strips_private_grant_query():
    from core.logging.access_privacy import MediaPlaybackAccessFilter

    output = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("client", "GET", "/media/play/artifact?grant=secret-grant&token=secret-token", "1.1", 206),
        None,
    )
    assert MediaPlaybackAccessFilter().filter(output)
    assert "secret-" not in output.getMessage()
    assert "GET /media/play/artifact HTTP/1.1" in output.getMessage()
