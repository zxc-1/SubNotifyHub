from __future__ import annotations

from typing import Any, Awaitable, Callable


async def route_pick_callback(
    ctx: Any,
    *,
    cancel_action: Callable[[Any], Awaitable[None]],
    correction_action: Callable[[Any], Awaitable[None]],
    commit_action: Callable[[Any], Awaitable[None]],
) -> None:
    action = str(getattr(ctx, "action", "") or "")
    if action == "x":
        await cancel_action(ctx)
        return
    if action == "e":
        await correction_action(ctx)
        return
    await commit_action(ctx)


async def run_share_pick_commit_pipeline(
    ctx: Any,
    state: Any,
    *,
    scan_share_and_compute_signature: Callable[[Any, Any], Awaitable[bool]],
    fetch_tmdb_detail_stage: Callable[[Any, Any], Awaitable[None]],
    persist_mapping_stage: Callable[[Any, Any], Awaitable[None]],
    subscribe_and_finalize_stage: Callable[[Any, Any], Awaitable[None]],
) -> None:
    if not await scan_share_and_compute_signature(ctx, state):
        return
    await fetch_tmdb_detail_stage(ctx, state)
    await persist_mapping_stage(ctx, state)
    await subscribe_and_finalize_stage(ctx, state)


__all__ = ["route_pick_callback", "run_share_pick_commit_pipeline"]
