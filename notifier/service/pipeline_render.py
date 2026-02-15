from __future__ import annotations

from typing import Optional

from core.logging import get_biz_logger
from domain.events import EnrichedContext, RenderedContext
from notifier.templates import renderer

biz = get_biz_logger(__name__)


async def render_step(ctx: EnrichedContext) -> Optional[RenderedContext]:
    """render: template render -> text."""
    with biz.entry(domain="Pipeline", action="render", group_title="渲染模板"):
        local_meta = ctx.local_meta
        tmdb_meta = ctx.tmdb_meta
        mediainfo = ctx.mediainfo
        is_adult = ctx.is_adult
        nfo_meta = ctx.nfo_meta

        try:
            biz.step("执行模板渲染", i=1, total=2)
            text = renderer.render(local_meta, tmdb_meta, mediainfo, is_adult, nfo_meta)
            biz.detail("渲染完成", text_len=len(text or ""))
        except Exception as exc:
            biz.fail(
                "模板渲染异常",
                exc=exc,
                local_title=getattr(local_meta, "title", None),
                tmdb_id=getattr(tmdb_meta, "tmdb_id", None) if tmdb_meta else None,
            )
            text = None

        if text is None:
            biz.warning("模板渲染结果为空（None）", stage="pipeline_render", reason="render_none")
            return None

        biz.step("构建 RenderedContext", i=2, total=2)
        return RenderedContext(**ctx.model_dump(exclude={"text"}), text=text)
