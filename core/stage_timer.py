from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, List, Tuple


@dataclass
class StageTimer:
    """Lightweight stage timing helper.

    Goals:
    - record per-stage elapsed_ms
    - provide top slow stages for troubleshooting
    - avoid raising from logging/metrics paths
    """

    t0: float = field(default_factory=time.perf_counter)
    stage_ms: Dict[str, int] = field(default_factory=dict)

    def mark(self, stage: str, t_start: float) -> None:
        try:
            self.stage_ms[str(stage)] = int((time.perf_counter() - float(t_start)) * 1000)
        except Exception:
            self.stage_ms[str(stage)] = -1

    def total_ms(self) -> int:
        try:
            return int((time.perf_counter() - float(self.t0)) * 1000)
        except Exception:
            return -1

    def top_slow(self, n: int = 5) -> List[Tuple[str, int]]:
        try:
            items = list(self.stage_ms.items())
            items.sort(key=lambda kv: (kv[1] if isinstance(kv[1], int) else -1), reverse=True)
            return items[: int(n)]
        except Exception:
            return []
