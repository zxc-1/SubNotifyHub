from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class DashboardServicesResult:
    """Connectivity payload for /api/dashboard/services."""

    services: Dict[str, Dict[str, Any]]
    updated_at: Optional[str] = None
    partial: bool = False
    degraded_components: List[str] = field(default_factory=list)


