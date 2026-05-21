from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ChallengeDetection:
    kind: str | None
    reason: str = ""
    details: dict[str, Any] = field(default_factory=dict)
