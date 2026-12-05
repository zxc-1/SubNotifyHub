"""Translate a provider's HTTP 429 Retry-After into an absolute UTC deadline."""

from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx


def retry_after_at_ms(response: httpx.Response, now_ms: int) -> int | None:
    if response.status_code != 429 or not (value := response.headers.get("Retry-After", "").strip()):
        return None
    try:
        if value.isascii() and value.isdecimal():
            when = datetime.fromtimestamp(now_ms / 1000, UTC) + timedelta(seconds=int(value))
        else:
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
        return max(now_ms, round(when.timestamp() * 1000))
    except (ValueError, TypeError, OverflowError, OSError):
        return None
