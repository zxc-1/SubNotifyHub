import pytest
from pydantic import ValidationError

from forward_bridge.models import ForwardSubscribePayload


@pytest.mark.parametrize("raw_season", [0, -1, "-1", "not-a-season"])
def test_forward_subscribe_payload_rejects_invalid_season(raw_season):
    with pytest.raises(ValidationError):
        ForwardSubscribePayload(tmdbid="321", season=raw_season)
