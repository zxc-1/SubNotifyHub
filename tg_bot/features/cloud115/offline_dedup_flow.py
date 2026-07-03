"""Exact-name orchestration layer for Cloud115 offline dedup."""

from __future__ import annotations

from typing import Optional

from .offline_submit_dedup import (
    DedupResult,
    _apply_persistent_dedup,
    _apply_window_dedup,
    _build_persistent_early_msgs,
    _window_early_msgs,
    rollback_failed_seen_counts,
)


async def apply_dedup(
    *,
    urls,
    chat_id: int,
    user_id: int,
    label: str,
    dup_persistent: bool,
    dup_window_min: int,
    dup_cb_prefix: str,
    wp_path_id_override: Optional[int],
) -> DedupResult:
    urls = list(urls)
    if dup_persistent:
        filtered, skipped, events, prompt_infos = await _apply_persistent_dedup(
            urls=urls,
            chat_id=chat_id,
            user_id=user_id,
            dup_cb_prefix=dup_cb_prefix,
            wp_path_id_override=wp_path_id_override,
        )
        prompt_msgs = [prompt["msg"] for prompt in prompt_infos]
        early_msgs = None
        if not filtered:
            early_msgs = _build_persistent_early_msgs(
                urls=urls,
                skipped=skipped,
                events=events,
                prompt_infos=prompt_infos,
                label=label,
                dup_cb_prefix=dup_cb_prefix,
                chat_id=chat_id,
                user_id=user_id,
            )
        return DedupResult(
            filtered=filtered,
            skipped=skipped,
            events=events,
            prompt_infos=prompt_infos,
            prompt_msgs=prompt_msgs,
            early_msgs=early_msgs,
        )

    filtered, skipped, events = await _apply_window_dedup(urls=urls, dup_window_min=dup_window_min)
    early_msgs = (
        None
        if filtered
        else _window_early_msgs(
            urls=urls,
            skipped=skipped,
            label=label,
            dup_window_min=dup_window_min,
            chat_id=chat_id,
            user_id=user_id,
        )
    )
    return DedupResult(
        filtered=filtered,
        skipped=skipped,
        events=events,
        prompt_infos=[],
        prompt_msgs=[],
        early_msgs=early_msgs,
    )


__all__ = ["apply_dedup", "rollback_failed_seen_counts"]
