import pytest
from pydantic import ValidationError

from forward_bridge.models import ForwardSubscribePayload


@pytest.mark.parametrize("raw_season", [-1, "-1", "S-01", True, 0.5, "not-a-season"])
def test_forward_subscribe_payload_rejects_invalid_season(raw_season):
    with pytest.raises(ValidationError):
        ForwardSubscribePayload(tmdbid="321", season=raw_season)


@pytest.mark.parametrize("raw_season", [0, 0.0, "0", "S00", "Season 00", "第0季"])
def test_forward_subscribe_payload_preserves_special_season(raw_season):
    assert ForwardSubscribePayload(tmdbid="321", season=raw_season).season == 0
