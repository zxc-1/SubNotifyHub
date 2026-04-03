from __future__ import annotations

from collections.abc import Callable
from typing import Any

MigrationFn = Callable[[Any], None]

MIGRATION_REGISTRY: dict[str, tuple[MigrationFn, ...]] = {
    "share_map": (),
    "offline": (),
    "hotlist": (),
    "failed_updates": (),
}
