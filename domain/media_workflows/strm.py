"""Private playback data resolved for a single request."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class PlaybackTarget:
    """Transport details for the playback handler, excluded from logs and public views."""

    url: str = field(repr=False)
    headers: dict[str, str] = field(repr=False)
    expires_at_ms: int | None
    requires_cookie: bool
    ua_bound: bool
    provider_id: str = "pan115"
