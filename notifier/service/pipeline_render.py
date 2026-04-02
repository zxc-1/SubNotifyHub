from __future__ import annotations

from typing import Optional

from core.logging import get_biz_logger
from domain.events import EnrichedContext, RenderedContext
from notifier.templates import renderer

biz = get_biz_logger(__name__)


async def render_step(ctx: EnrichedContext) -> Optional[RenderedContext]:
    """render: template render -> text."""
    with biz.entry(domain="通知流水线", action="渲染模板", group_title="渲染模板"):
        local_meta = ctx.local_meta
        tmdb_meta = ctx.tmdb_meta
        mediainfo = ctx.mediainfo
        is_adult = ctx.is_adult
        nfo_meta = ctx.nfo_meta

        try:
            biz.step("执行模板渲染", i=1, total=2)
            text = renderer.render(local_meta, tmdb_meta, mediainfo, is_adult, nfo_meta)
            biz.ok(
                "✅ 模板渲染成功：已生成通知文案。无需操作。",
                文案长度=len(text or ""),
                是否成人=bool(is_adult),
            )
        except Exception as exc:
            biz.fail(
                "❌ 模板渲染失败：模板执行发生异常，无法生成通知文案。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "建议检查模板字段与输入数据是否匹配，并查看异常栈定位问题。",
                阶段="渲染模板",
                local_title=getattr(local_meta, "title", None),
                tmdb_id=getattr(tmdb_meta, "tmdb_id", None) if tmdb_meta else None,
                原因="模板异常",
                reason="template_render_failed",
                exc=exc,
            )
            text = None

        if text is None:
            biz.fail(
                "❌ 模板渲染失败：渲染结果为空（None），无法继续构建通知。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "建议检查模板是否返回字符串，以及上游字段是否被过滤器清空。",
                阶段="渲染模板",
                原因="渲染结果为空",
                reason="render_none",
            )
            return None

        biz.step("构建 RenderedContext（进入选图源阶段）", i=2, total=2)
        return RenderedContext(**ctx.model_dump(exclude={"text"}), text=text)
