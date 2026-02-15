from __future__ import annotations

from typing import Any, Dict, Optional

from domain.events import SourceEvent
from notifier.models import NotificationContent
from notifier.service.pipeline import build_content, enrich, extract_meta, render_step, resolve_covers
from notifier.service.step_runner import build_default_runner


async def process_via_pipeline(payload: Dict[str, Any] | SourceEvent) -> Optional[NotificationContent]:
    """Process one inbound payload into a NotificationContent via the pipeline.

    This is the historical Emby pipeline implementation:
      extract_meta → enrich → render → resolve_covers → build_content

    It remains the fallback path even when registry dispatching is used.
    """
    # P2: configurable step runner (default keeps historical behavior)
    runner = build_default_runner()
    out = await runner.run(payload)
    if out is not None:
        return out

    # Fallback: explicit chain (kept for backward compatibility / debugging)
    meta = await extract_meta(payload)
    if meta is None:
        return None
    enriched = await enrich(meta)
    rendered = await render_step(enriched)
    if rendered is None:
        return None
    covers = await resolve_covers(rendered)
    return build_content(covers)


async def process_emby_item(payload: Dict[str, Any] | SourceEvent) -> Optional[NotificationContent]:
    """Backward-compatible entrypoint: Emby webhook payload -> NotificationContent."""
    return await process_via_pipeline(payload)
