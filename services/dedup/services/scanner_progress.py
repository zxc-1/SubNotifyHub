from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Optional


def get_estimated_remaining_time(scanner: Any, task_id: str) -> Optional[float]:
    stats = scanner._scan_stats.get(task_id)
    if not stats:
        return None
    return stats.get("estimated_remaining_seconds")


def update_estimated_time(
    scanner: Any,
    task_id: str,
    processed_count: int,
    total_count: int,
) -> Optional[float]:
    stats = scanner._scan_stats.get(task_id)
    if not stats or total_count <= 0 or processed_count <= 0:
        return None

    start_time = stats.get("start_time")
    if not start_time:
        return None

    if isinstance(start_time, datetime):
        now = datetime.now(start_time.tzinfo)
        elapsed = float(max((now - start_time).total_seconds(), 0.0))
    else:
        elapsed = float(time.perf_counter() - float(start_time))
    if elapsed <= 0:
        return None

    speed = processed_count / elapsed
    if speed <= 0:
        return None

    remaining_count = max(total_count - processed_count, 0)
    estimated_remaining = max(remaining_count / speed, 0.0)
    stats["processed_count"] = processed_count
    stats["total_count"] = total_count
    stats["estimated_remaining_seconds"] = estimated_remaining
    return estimated_remaining


async def check_pause(scanner: Any, task_id: str) -> None:
    if task_id in scanner._pause_events:
        await scanner._pause_events[task_id].wait()
