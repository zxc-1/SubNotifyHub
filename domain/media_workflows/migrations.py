"""Result of checking or applying the media schema."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MigrationReport:
    applied: tuple[int, ...]
    current_version: int
