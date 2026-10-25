from __future__ import annotations

from typing import Any

from services.netdisk_rapid.errors import NetdiskRapidError


class Pan115OpenRapidStrategy:
    """Retired Rapid target; historical task records still accept 115_open."""

    def __init__(self, **_kwargs: Any) -> None:
        pass

    async def rapid_upload(self, *_args: Any, **_kwargs: Any):
        raise NetdiskRapidError("TARGET_TYPE_RETIRED", "Rapid supports the 115 Cookie target")
