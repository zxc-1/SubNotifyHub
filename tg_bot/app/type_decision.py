"""Routing decision helpers for inbound URL sets.

Policy (v8):
- Only 3 actionable types are counted: share / offline / hdhive.
- telegra is a container; resolve first, then decide.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class ActionTypeSummary:
    share_n: int
    offline_n: int
    hdhive_n: int

    @property
    def has_share(self) -> bool:
        return self.share_n > 0

    @property
    def has_offline(self) -> bool:
        return self.offline_n > 0

    @property
    def has_hdhive(self) -> bool:
        return self.hdhive_n > 0

    @property
    def type_count(self) -> int:
        return int(self.has_share) + int(self.has_offline) + int(self.has_hdhive)


def summarize_action_types(
    *,
    share_urls: Iterable[str] | None,
    offline_urls: Iterable[str] | None,
    hdhive_urls: Iterable[str] | None,
) -> ActionTypeSummary:
    s = len(list(share_urls or []))
    o = len(list(offline_urls or []))
    h = len(list(hdhive_urls or []))
    return ActionTypeSummary(share_n=s, offline_n=o, hdhive_n=h)
