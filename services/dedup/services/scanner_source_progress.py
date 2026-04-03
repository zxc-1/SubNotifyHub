from __future__ import annotations

from typing import Any, Callable, Optional


async def notify_source_progress(
    scanner: Any,
    task_id: str,
    scanned_count: int,
    current_path: str,
    progress_callback: Optional[Callable[[Any], None]],
) -> None:
    await scanner._task_store.update_task(
        task_id,
        progress=min(45.0, scanned_count / 100),
        scanned_count=scanned_count,
        current_path=current_path[:50],
    )
    if progress_callback:
        task = await scanner._task_store.get_task(task_id)
        if task:
            progress_callback(task)
