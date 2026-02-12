from __future__ import annotations

"""115 share port definitions (P1).

Application/domain code should depend on this protocol rather than importing
:mod:`integrations.share115` directly.

Concrete adapters live in :mod:`integrations`.
"""

from typing import Any, Protocol, runtime_checkable, Tuple


@runtime_checkable
class Share115Gateway(Protocol):
    """Minimal gateway for 115 share operations used by share_resolver."""

    def parse_share_url(self, share_url: str) -> Tuple[str, str]:
        """Parse a share url into (share_code, receive_code)."""
        ...

    async def resolve_best_video_for_share(
        self,
        *,
        share_code: str,
        receive_code: str | None,
        max_depth: int,
        max_dir_scans: int,
    ) -> dict[str, Any]:
        """Resolve the best video evidence for a share code.

        Returns a dict compatible with integrations.share115.resolve_best_video_for_share output.
        """
        ...
