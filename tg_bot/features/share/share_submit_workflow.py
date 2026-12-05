from __future__ import annotations

from typing import Any

from core.exceptions.policy import runtime_policy_log_kwargs
from core.logging import get_biz_logger

from .share_entry_context import ShareEntryContext
from .share_subscription_gateway import ShareSubscriptionGateway

biz = get_biz_logger(__name__)


class ShareSubmitWorkflow:
    owner = "share_submit_workflow"

    def __init__(self, gateway: ShareSubscriptionGateway | None = None) -> None:
        self.gateway = gateway or ShareSubscriptionGateway()

    def build_trace(self, tmdb_id: int | None) -> Any:
        return self.gateway.build_trace(tmdb_id)

    async def handle_submit(self, ctx: ShareEntryContext) -> None:
        share_code = self.gateway.extract_guard_share_code(ctx.share_url)
        guard_key = f"share_resolve:{share_code}" if share_code else ""
        async with self.gateway.singleflight_guard(guard_key, ttl_sec=600.0) as ok:
            if (not ok) and share_code:
                await self.gateway.notify_merged_request(ctx=ctx, share_code=share_code)
                return
            processing_id = await self.gateway.prepare_processing_message(ctx=ctx)

            try:
                res = await self.gateway.run_share_resolution(ctx=ctx)
            except Exception as exc:
                biz.fail(
                    "❌ [分享解析]处理流程崩溃：分享链接解析过程中发生未预期的异常。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                    "可能原因：网络连接中断、115 API 返回异常数据、TMDB 搜索服务不可用、或代码逻辑错误。"
                    "影响：用户无法完成分享订阅,需要重新尝试或联系管理员",
                    exc_info=True,
                    **runtime_policy_log_kwargs("share.entry.runtime_failed"),
                )
                try:
                    reason = str(exc).strip() or type(exc).__name__
                except Exception as exc2:
                    biz.detail(
                        "ℹ️ [分享解析]获取异常信息失败：无法提取异常对象的字符串表示。"
                        "可能原因：异常对象的 __str__ 方法本身抛出异常、或异常对象包含不可序列化的数据。"
                        "影响：用户会看到异常类型名而非详细错误信息,但不影响错误处理流程",
                        error=type(exc2).__name__,
                    )
                    reason = type(exc).__name__
                if len(reason) > 160:
                    reason = reason[:158] + "…"
                await self.gateway.emit_share_message(
                    chat_id=ctx.chat_id,
                    processing_id=processing_id,
                    msg=f"❌ 解析失败：{reason}（已记录日志）",
                    final=True,
                )
                return

            if res.get("ok") and res.get("tmdb_id"):
                share_url_eff = self.gateway.build_resolved_share_url(ctx.share_url, res)
                tmdb_id = int(res["tmdb_id"])
                season = res.get("season")
                mt = res.get("media_type") or (res.get("picked") or {}).get("media_type") or ""
                picked = res.get("picked") if isinstance(res.get("picked"), dict) else None
                share_title_hint = str(res.get("share_title") or res.get("hint_name") or res.get("filename") or "").strip()
                file_sig_hint = str(res.get("file_sig") or "").strip() or None

                if await self.gateway.emit_weak_confirmation_if_needed(
                    chat_id=ctx.chat_id,
                    processing_id=processing_id,
                    res=res,
                ):
                    return

                reply = await self.gateway.handle_share_link(
                    ctx.chat_id,
                    tmdb_id,
                    share_url_eff,
                    user_id=ctx.user_id,
                    season=int(season) if season is not None else None,
                    media_type=str(mt or ""),
                    file_sig=file_sig_hint,
                    picked=picked,
                    share_title_hint=share_title_hint,
                    auto_matched=bool(res.get("from") == "auto"),
                )
                reply = await self.gateway.augment_success_reply(
                    reply=reply,
                    res=res,
                    tmdb_id=tmdb_id,
                    season=season,
                    mt=str(mt or ""),
                    picked=picked,
                    file_sig_hint=file_sig_hint,
                )
                await self.gateway.emit_share_message(
                    chat_id=ctx.chat_id,
                    processing_id=processing_id,
                    msg=reply,
                    final=True,
                )
                return

            reason = str(res.get("reason") or "")
            if reason == "need_pick":
                await self.gateway.handle_need_pick_result(
                    chat_id=ctx.chat_id,
                    user_id=ctx.user_id,
                    processing_id=processing_id,
                    share_url=ctx.share_url,
                    res=res,
                )
                return

            fallback = self.gateway.build_no_tmdb_fallback_payload(reason, res)
            await self.gateway.emit_share_message(
                chat_id=ctx.chat_id,
                processing_id=processing_id,
                msg=fallback["message"],
            )


def build_share_entry_trace(tmdb_id: int | None) -> dict[str, Any]:
    return ShareSubmitWorkflow().build_trace(tmdb_id).as_dict()


async def handle_share_without_tmdb(
    chat_id: int,
    user_id: int,
    share_url: str,
    *,
    hint_text: str | None = None,
    hint_text_raw: str | None = None,
    season_hint: int | None = None,
    edit_message_id: int | None = None,
    share_submit_gateway: Any | None = None,
) -> None:
    await ShareSubmitWorkflow(gateway=share_submit_gateway).handle_submit(
        ShareEntryContext(
            chat_id=chat_id,
            user_id=user_id,
            share_url=share_url,
            hint_text=hint_text,
            hint_text_raw=hint_text_raw,
            season_hint=season_hint,
            edit_message_id=edit_message_id,
        )
    )
