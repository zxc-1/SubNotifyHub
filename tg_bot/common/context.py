from __future__ import annotations

"""Runtime context object.

This is optional and is introduced to improve testability and observability.
Handlers may accept an optional `ctx` parameter, but existing handlers can
ignore it.
"""

from dataclasses import dataclass
from typing import Any, Callable, Optional


@dataclass
class UpdateContext:
    update_id: Optional[str] = None
    chat_id: Optional[int] = None
    user_id: Optional[int] = None
    chat_type: Optional[str] = None

    # Dependency handles (optional)
    settings: Any = None
    http_client: Any = None

    now: Optional[Callable[[], float]] = None
