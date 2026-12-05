"""Subscription actors supplied by an authenticated entry point."""

from dataclasses import dataclass

from ._validation import require_ids


@dataclass(frozen=True, slots=True)
class MediaActor:
    key: str
    is_admin: bool
    scopes: frozenset[str]

    def __post_init__(self) -> None:
        require_ids(key=self.key)
