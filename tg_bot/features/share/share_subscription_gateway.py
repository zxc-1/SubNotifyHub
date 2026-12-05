from __future__ import annotations

from importlib import import_module
from types import ModuleType
from typing import Any

from .share_entry_context import ShareEntryContext, ShareEntryTrace


def _resolve_no_tmdb_module() -> ModuleType:
    return import_module("tg_bot.features.share.resolve_no_tmdb")


class ShareSubscriptionGateway:
    owner = "share_subscription_gateway"

    def build_trace(self, tmdb_id: int | None) -> ShareEntryTrace:
        return ShareEntryTrace(
            fallback_reply_code=("share_no_tmdb_fallback" if tmdb_id is None else None),
        )

    def build_no_tmdb_fallback_payload(self, reason: str, res: dict[str, Any]) -> dict[str, str]:
        return _resolve_no_tmdb_module().build_share_no_tmdb_fallback_payload(reason, res)

    def extract_guard_share_code(self, share_url: str) -> str:
        return _resolve_no_tmdb_module()._extract_guard_share_code(share_url)

    def singleflight_guard(self, guard_key: str, *, ttl_sec: float):
        return _resolve_no_tmdb_module().SINGLEFLIGHT.guard(guard_key, ttl_sec=ttl_sec)

    async def notify_merged_request(self, *, ctx: ShareEntryContext, share_code: str) -> None:
        await _resolve_no_tmdb_module()._notify_merged_request(
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            share_code=share_code,
            edit_message_id=ctx.edit_message_id,
        )

    async def prepare_processing_message(self, *, ctx: ShareEntryContext) -> int | None:
        return await _resolve_no_tmdb_module()._prepare_processing_message(ctx.chat_id, ctx.edit_message_id)

    async def run_share_resolution(self, *, ctx: ShareEntryContext) -> dict[str, Any]:
        return await _resolve_no_tmdb_module()._run_share_resolution(
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            share_url=ctx.share_url,
            hint_text=ctx.hint_text,
            hint_text_raw=ctx.hint_text_raw,
            season_hint=ctx.season_hint,
        )

    async def emit_share_message(
        self,
        *,
        chat_id: int,
        processing_id: int | None,
        msg: Any,
        reply_markup: dict[str, Any] | None = None,
        final: bool = False,
    ) -> None:
        await _resolve_no_tmdb_module()._emit_share_message(
            chat_id=chat_id,
            processing_id=processing_id,
            msg=msg,
            reply_markup=reply_markup,
            final=final,
        )

    def build_resolved_share_url(self, share_url: str, res: dict[str, Any]) -> str:
        return _resolve_no_tmdb_module()._build_resolved_share_url(share_url, res)

    async def emit_weak_confirmation_if_needed(
        self,
        *,
        chat_id: int,
        processing_id: int | None,
        res: dict[str, Any],
    ) -> bool:
        return await _resolve_no_tmdb_module()._emit_weak_confirmation_if_needed(
            chat_id=chat_id,
            processing_id=processing_id,
            res=res,
        )

    async def handle_share_link(
        self,
        chat_id: int,
        tmdb_id: int,
        share_url: str,
        *,
        user_id: int | None = None,
        season: int | None = None,
        media_type: str | None = None,
        file_sig: str | None = None,
        picked: dict[str, Any] | None = None,
        share_title_hint: str | None = None,
        auto_matched: bool = False,
    ) -> Any:
        return (
            await _resolve_no_tmdb_module()
            ._share_usecase_module()
            .handle_share_link(
                chat_id,
                tmdb_id,
                share_url,
                user_id=user_id,
                season=season,
                media_type=media_type,
                file_sig=file_sig,
                picked=picked,
                share_title_hint=share_title_hint,
                auto_matched=auto_matched,
            )
        )

    async def augment_success_reply(
        self,
        *,
        reply: Any,
        res: dict[str, Any],
        tmdb_id: int,
        season: int | None,
        mt: str,
        picked: dict[str, Any] | None,
        file_sig_hint: str | None,
    ) -> Any:
        return await _resolve_no_tmdb_module()._augment_success_reply(
            reply=reply,
            res=res,
            tmdb_id=tmdb_id,
            season=season,
            mt=mt,
            picked=picked,
            file_sig_hint=file_sig_hint,
        )

    async def handle_need_pick_result(
        self,
        *,
        chat_id: int,
        user_id: int | None = None,
        processing_id: int | None,
        share_url: str,
        res: dict[str, Any],
    ) -> bool:
        return await _resolve_no_tmdb_module()._handle_need_pick_result(
            chat_id=chat_id,
            user_id=user_id,
            processing_id=processing_id,
            share_url=share_url,
            res=res,
        )
