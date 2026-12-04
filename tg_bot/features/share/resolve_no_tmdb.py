"""Share-flow fallback driver when TMDB id is not explicitly provided.

Split from tg_bot/share_flow_resolve.py (P1-4 refactor).
"""

from __future__ import annotations

import asyncio
from importlib import import_module
from types import ModuleType
from typing import TYPE_CHECKING, Any, Dict, Optional

from core.logging import get_biz_logger
from core.singleflight import SINGLEFLIGHT
from core.suppress import safe_hash8
from integrations.share115 import build_share_url, pick_share_host_from_url

if TYPE_CHECKING:
    from tg_bot.common.outmsg import TgOutMessage

biz = get_biz_logger(__name__)


def _submit_workflow_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_submit_workflow")


def _outmsg_module() -> ModuleType:
    return import_module("tg_bot.common.outmsg")


def _pick_ui_module() -> ModuleType:
    return import_module("tg_bot.common.pick_ui")


def _share_format_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_format")


def _share_usecase_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_usecase")


def _share_map_module() -> ModuleType:
    return import_module("tg_bot.storage.tables.share_map")


def _tg_bot_api_module() -> ModuleType:
    return import_module("ports.tg_bot_api")


def _resolve_tmdb_module() -> ModuleType:
    return import_module("tg_bot.features.share.resolve_tmdb")


_STATIC_REASON_MESSAGES = {
    "share_scan_incomplete": "⚠️ 分享目录尚未完整读取，暂不自动绑定影视。请稍后重试或在目录分析中继续检查。",
    "share_no_video": "⚠️ 分享中没有识别到视频文件。",
    "share115_temp_unavailable": (
        "⚠️ 识别到 115 分享链接，但当前无法读取分享内容（可能触发 115 风控/限流，或需要有效 CLOUD115_COOKIE）。\n\n"
        "建议：\n- 稍后再试（通常几分钟到几十分钟会恢复）\n- 配置/更新 CLOUD115_COOKIE 后重试\n"
        "- 或发链接时同时带上片名/年份（例如：沙丘2 2024 + 链接）\n- 或直接附带 tmdb:12345 / 用 /bind <tmdb_id> <分享链接>"
    ),
    "share_evidence_incomplete": (
        "⚠️ 已读取 115 分享内容，但从文件/目录名中无法得到足够的片名信息（命名过短/全是标签/仅数字）。\n\n"
        "建议：\n- 分享包含片名的最外层文件夹（不要只分享 00001.m2ts 这类文件）\n- 或发链接时同时带上片名/年份\n- 或直接附带 tmdb:12345 / 用 /bind 绑定"
    ),
    "share115_permission": (
        "⚠️ 识别到 115 分享链接，但当前账号无法读取分享内容（需要登录/无权限）。\n\n"
        "建议：\n- 先用 /account 检查并完成 115 登录（cookie 过期也会这样）\n- 或换一个公开可访问的分享链接测试\n"
        "- 或发链接时同时带上片名/年份\n- 或直接附带 tmdb:12345 / 用 /bind <tmdb_id> <分享链接>"
    ),
    "share115_bad_code": (
        "⚠️ 识别到 115 分享链接，但提取码/访问码可能不正确，导致无法读取目录内容。\n\n"
        "建议：\n- 确认链接里的 password=xxxx 是否正确（注意复制是否缺字/多符号）\n"
        "- 或重新生成分享链接并再试一次\n- 或直接附带 tmdb:12345 / 用 /bind <tmdb_id> <分享链接>\n\n"
        "💡 也可直接回复提取码（3-16 位），我会自动关联到上一条分享链接并重试（10 分钟内有效）。"
    ),
    "share115_expired": (
        "⚠️ 识别到 115 分享链接，但分享可能已失效/被取消/不存在，无法读取内容。\n\n"
        "建议：\n- 让对方重新生成分享链接（并确认提取码）\n- 或直接附带 tmdb:12345 / 用 /bind <tmdb_id> <分享链接>"
    ),
    "share115_read_failed": (
        "⚠️ 识别到 115 分享链接，但未能读取到目录/文件列表（可能权限/失效/风控）。\n\n"
        "建议：\n- 用 /account 检查 115 登录状态\n- 确认提取码正确\n- 或发链接时同时带上片名/年份 / 直接用 /bind 绑定 TMDB"
    ),
    "no_hints": (
        "⚠️ 识别到 115 分享链接，但无法从链接本身拿到片名（且读取分享内容失败/需要权限）。\n"
        "建议：\n- 发链接时同时带上片名/年份（例如：沙丘2 2024 + 链接）\n- 或直接附带 tmdb:12345 / 用 /bind <tmdb_id> <分享链接>\n\n"
        "💡 也可直接回复提取码（3-16 位），我会自动关联到上一条分享链接并重试（10 分钟内有效）。"
    ),
    "no_tmdb_api_key": (
        "⚠️ 已识别到 115 分享链接，但当前未配置 TMDB_API_KEY（TMDB v3 API Key），因此无法自动搜索匹配。\n\n"
        "你可以：\n- 配置 TMDB_API_KEY 后重试\n- 或直接在消息里附带 tmdb:12345 / 用 /bind <tmdb_id> <分享链接>"
    ),
    "no_video_found": (
        "⚠️ 读取到 115 分享，但没有识别到视频文件。\n"
        "可能原因：\n- 分享的是蓝光/BDMV 目录，视频在更深层级\n- 分享内容为空或仅包含非视频文件\n\n"
        "建议：分享包含片名的最外层文件夹，或在消息里附带 tmdb:12345 / 用 /bind 绑定。"
    ),
}


async def handle_share_without_tmdb(
    chat_id: int,
    user_id: int,
    share_url: str,
    *,
    hint_text: Optional[str] = None,
    hint_text_raw: Optional[str] = None,
    season_hint: Optional[int] = None,
    edit_message_id: Optional[int] = None,
    share_submit_gateway: Any | None = None,
) -> None:
    """Public wrapper (used by tg_bot.service)."""
    return await _submit_workflow_module().handle_share_without_tmdb(
        chat_id,
        user_id,
        share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        season_hint=season_hint,
        edit_message_id=edit_message_id,
        share_submit_gateway=share_submit_gateway,
    )


__all__ = ["handle_share_without_tmdb", "SINGLEFLIGHT"]


def _extract_guard_share_code(share_url: str) -> str:
    try:
        from integrations.share115 import parse_share_url as _psu

        share_code, _receive_code = _psu(str(share_url or ""))
        return str(share_code or "").strip().lower()
    except Exception:
        return ""


async def _notify_merged_request(
    *,
    chat_id: int,
    user_id: int,
    share_code: str,
    edit_message_id: Optional[int],
) -> None:
    tg_api = _tg_bot_api_module()
    processing_id = int(edit_message_id) if edit_message_id else None
    message = "⏳ 检测到同一个分享码正在识别中：为了避免重复扫描/重复订阅，本次请求已合并。\n请稍等片刻：识别完成后会更新原先那条处理中消息。"
    try:
        if processing_id:
            await tg_api.tg_edit_message_kb(chat_id, processing_id, message, reply_markup=None)
        else:
            await tg_api.tg_send_message(chat_id, message)
    except Exception:
        biz.warn_once(
            "⚠️ 更新合并提示失败：已忽略（不影响后台识别）。建议：检查消息是否被删除/机器人是否被禁言。",
            key=f"share_no_tmdb:merge_notice:{chat_id}:{user_id}:{safe_hash8(share_code)}",
            exc_info=True,
        )
    biz.info(
        "ℹ️ [分享解析]同一分享码任务已在运行：本次请求已合并（不重复跑）。",
        stage="share_resolve",
        share_code_hash=safe_hash8(share_code),
        chat_id=chat_id,
        user_id=user_id,
    )


async def _prepare_processing_message(chat_id: int, edit_message_id: Optional[int]) -> Optional[int]:
    tg_api = _tg_bot_api_module()
    processing_id = int(edit_message_id) if edit_message_id else None
    if processing_id:
        try:
            await tg_api.tg_edit_message_kb(chat_id, processing_id, "⏳ 正在解析分享链接并搜索 TMDB…", reply_markup=None)
            return processing_id
        except Exception as exc:
            biz.warn_once(
                "⚠️ [分享解析]无法复用会话消息（将降级为发送新消息）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                exc=exc,
            )
            try:
                await tg_api.tg_delete_message(chat_id, int(processing_id))
            except Exception:
                biz.warn_once(
                    "⚠️ 清理旧会话消息失败：无法删除旧的处理中消息，已忽略（不影响主流程）。",
                    key="share_no_tmdb:delete_old_processing",
                    chat_id=chat_id,
                    message_id=int(processing_id) if processing_id else None,
                    exc_info=True,
                )
    return await tg_api.tg_send_message_ret(chat_id, "⏳ 正在解析分享链接并搜索 TMDB…")


async def _emit_share_message(
    *,
    chat_id: int,
    processing_id: Optional[int],
    msg: Any,
    reply_markup: Optional[Dict[str, Any]] = None,
    final: bool = False,
) -> None:
    tg_api = _tg_bot_api_module()
    outmsg_cls = _outmsg_module().TgOutMessage
    text = str(msg.text or "") if isinstance(msg, outmsg_cls) else str(msg or "")
    keyboard = reply_markup if reply_markup is not None else (msg.reply_markup if isinstance(msg, outmsg_cls) else None)
    if final:
        keyboard = None
    if processing_id:
        try:
            await tg_api.tg_edit_message_kb(chat_id, processing_id, text, reply_markup=keyboard)
            return
        except Exception:
            biz.detail(
                "ℹ️ [分享解析]编辑处理中消息失败：无法更新 Telegram 消息内容。"
                "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                "影响：用户会看到旧的处理中消息,但不影响实际功能",
                exc_info=True,
            )
    await tg_api.tg_send_message(chat_id, text, reply_markup=keyboard)


async def _run_share_resolution(
    *,
    chat_id: int,
    user_id: int,
    share_url: str,
    hint_text: Optional[str],
    hint_text_raw: Optional[str],
    season_hint: Optional[int],
) -> Dict[str, Any]:
    from application.usecases.subscription_entrypoints import get_native_subscription_backend, library_actor, native_selected

    if native_selected():
        from application.usecases.share_resolver.repo import get_mapping, init_db
        from domain.share115.url import parse_share_url

        await asyncio.to_thread(init_db)
        share_code, password = parse_share_url(share_url)
        cached = await asyncio.to_thread(get_mapping, share_code) if share_code else None
        if not password and cached and cached.get("receive_code"):
            share_url = build_share_url(share_code, cached["receive_code"], pick_share_host_from_url(share_url)) or share_url
        result = await get_native_subscription_backend().recognize_share(
            library_actor("tg", str(user_id)),
            share_url,
            hint_text=hint_text or hint_text_raw,
            season=season_hint,
            cached_mapping=cached,
        )
        if result.get("ok") and result.get("share_code") and result.get("tmdb_id"):
            from application.usecases.share_resolver.repo import upsert_mapping

            picked = result.get("picked") or {}
            await asyncio.to_thread(
                upsert_mapping,
                share_code=result["share_code"],
                receive_code=result.get("receive_code"),
                tmdb_id=result["tmdb_id"],
                media_type=result["media_type"],
                title=result.get("title"),
                year=result.get("year"),
                season=result.get("season"),
                strength="strong",
                confidence=picked.get("confidence", picked.get("score", 0)),
                evidence_title=result.get("title"),
                evidence_year=result.get("year"),
                file_sig=result.get("file_sig"),
            )
        if result.get("reason") == "need_pick":
            from application.usecases.share_resolver.repo import cleanup_pending, create_pending_choice

            await asyncio.to_thread(cleanup_pending)
            result["token"] = await asyncio.to_thread(
                create_pending_choice,
                chat_id=chat_id,
                user_id=user_id,
                share_url=share_url,
                share_code=result.get("share_code"),
                receive_code=result.get("receive_code"),
                season=result.get("season"),
                evidence_title=result.get("title"),
                evidence_year=result.get("year"),
                evidence_media_type=result.get("media_type"),
                candidates=result.get("candidates", []),
                file_sig=result.get("file_sig"),
            )
        return result
    return await _resolve_tmdb_module()._resolve_tmdb_for_share(
        chat_id=chat_id,
        user_id=user_id,
        share_url=share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        season_hint=season_hint,
        explicit_tmdb_id=None,
    )


def _build_resolved_share_url(share_url: str, res: Dict[str, Any]) -> str:
    try:
        share_code = str(res.get("share_code") or "").strip()
        receive_code = str(res.get("receive_code") or "").strip()
        if share_code:
            return build_share_url(share_code, receive_code or None, pick_share_host_from_url(share_url)) or share_url
    except Exception as exc:
        biz.detail(
            "ℹ️ [分享解析]构建分享链接失败：无法重新组装带提取码的分享 URL。"
            "可能原因：share_code 格式异常、receive_code 包含非法字符、或 URL 构建函数逻辑错误。"
            "影响：使用原始链接继续处理,如果原始链接缺少提取码可能导致后续访问失败",
            error=type(exc).__name__,
        )
    return share_url


async def _emit_weak_confirmation_if_needed(
    *,
    chat_id: int,
    processing_id: Optional[int],
    res: Dict[str, Any],
) -> bool:
    try:
        pick_ui = _pick_ui_module()
        if (res.get("from") != "auto") or (str(res.get("auto_strength") or "") != "weak"):
            return False
        decision = str(res.get("decision") or "")
        token = str(res.get("weak_pick_token") or "")
        candidates = res.get("weak_candidates") or []
        if not (token and isinstance(candidates, list) and candidates and decision != "auto_subscribe_weak_single"):
            return False
        lines = []
        for idx, candidate in enumerate(candidates[:8]):
            try:
                lines.append(pick_ui.format_candidate_line(idx, candidate))
            except Exception as exc:
                biz.detail("⚠️ [分享解析] 候选项格式化失败：该候选条目将被跳过（不影响其它候选项显示）", exc=exc)
        header = "🤔 自动匹配置信度偏低，请在下方确认后再订阅（会自动绑定该分享码，下次不再询问）："
        await _emit_share_message(
            chat_id=chat_id,
            processing_id=processing_id,
            msg="\n".join([header] + (lines or [])),
            reply_markup=pick_ui.build_pick_keyboard(token, candidates[:8]),
        )
        return True
    except Exception:
        biz.detail(
            "ℹ️ [分享解析]弱自动匹配确认 UI 失败：无法显示低置信度匹配的确认界面。"
            "可能原因：候选项数据格式异常、键盘构建失败、或 Telegram 消息发送失败。"
            "影响：用户不会看到确认提示",
            exc_info=True,
        )
        try:
            if res.get("from") == "auto" and str(res.get("auto_strength") or "") == "weak" and str(res.get("decision") or "") != "auto_subscribe_weak_single":
                await _emit_share_message(
                    chat_id=chat_id,
                    processing_id=processing_id,
                    msg="⚠️ 自动匹配置信度偏低，需要你确认后再订阅（界面构建失败，已记录日志）。请稍后重试。",
                    final=True,
                )
                return True
        except Exception:
            biz.warn_once(
                "⚠️ 分享解析降级保护逻辑失败：已忽略（不影响后续订阅处理），建议检查 res/decision 字段形态。",
                key="share_no_tmdb:decision_guard_failed",
                exc_info=True,
            )
    return False


async def _mark_weak_mapping(
    *,
    share_code: str,
    receive_code: Optional[str],
    tmdb_id: int,
    media_type: str,
    title: str,
    year: Optional[int],
    season: Optional[int],
    confidence: float,
    evidence_title: Optional[str],
    evidence_year: Optional[int],
    file_sig: Optional[str],
) -> None:
    try:
        share_map = _share_map_module()
        await asyncio.to_thread(
            share_map.upsert_mapping,
            share_code=share_code,
            receive_code=receive_code,
            tmdb_id=int(tmdb_id),
            media_type=media_type,
            title=title,
            year=year,
            season=int(season) if season is not None else None,
            strength="weak",
            confidence=confidence,
            evidence_title=evidence_title,
            evidence_year=evidence_year,
            file_sig=file_sig,
        )
    except Exception:
        biz.detail(
            "ℹ️ [分享解析]弱映射写入失败：无法保存低置信度映射。可能原因：数据库写入失败、参数格式异常、或数据库连接中断。",
            exc_info=True,
        )


async def _augment_success_reply(
    *,
    reply: TgOutMessage,
    res: Dict[str, Any],
    tmdb_id: int,
    season: Optional[int],
    mt: str,
    picked: Optional[Dict[str, Any]],
    file_sig_hint: Optional[str],
) -> TgOutMessage:
    try:
        outmsg_cls = _outmsg_module().TgOutMessage
        share_format = _share_format_module()
        text = str(getattr(reply, "text", reply) or "").strip()
        keyboard = getattr(reply, "reply_markup", None) if isinstance(reply, outmsg_cls) else None
        prefix_lines: list[str] = []

        if str(res.get("from") or "") == "series_cache":
            prefix_lines.append("✅ 全局剧缓存命中（中英别名）")

        token = str(res.get("weak_pick_token") or "").strip()
        candidates = res.get("weak_candidates") or []
        if (
            str(res.get("from") or "") == "auto"
            and str(res.get("auto_strength") or "") == "weak"
            and str(res.get("decision") or "") == "auto_subscribe_weak_single"
            and token
            and isinstance(candidates, list)
            and len(candidates) <= 1
        ):
            share_code = str(res.get("share_code") or "").strip()
            receive_code = str(res.get("receive_code") or "").strip() or None
            if share_code:
                await _mark_weak_mapping(
                    share_code=share_code,
                    receive_code=receive_code,
                    tmdb_id=int(tmdb_id),
                    media_type=str(mt or (picked or {}).get("media_type") or "movie"),
                    title=str((picked or {}).get("title") or ""),
                    year=share_format._to_int((picked or {}).get("year")),
                    season=season,
                    confidence=float((picked or {}).get("score") or 0.0),
                    evidence_title=str(res.get("share_title") or "") or None,
                    evidence_year=None,
                    file_sig=file_sig_hint,
                )
            prefix_lines.insert(0, "⚠️ 仅 1 个候选：已自动订阅（弱）。如匹配有误请点下方【纠错】重新选择。")
            correction_row = [{"text": "✏️ 纠错", "callback_data": f"tgp:{token}:e"}]
            if isinstance(keyboard, dict) and isinstance(keyboard.get("inline_keyboard"), list):
                keyboard = {"inline_keyboard": [correction_row] + list(keyboard.get("inline_keyboard") or [])}
            else:
                keyboard = {"inline_keyboard": [correction_row]}

        if prefix_lines:
            text = ("\n".join(prefix_lines) + ("\n\n" + text if text else "")).strip()
        return outmsg_cls(text=text, reply_markup=keyboard)
    except Exception:
        biz.detail(
            "ℹ️ [分享解析]订阅后通知/标记注入失败：无法在订阅成功消息中添加额外提示信息。"
            "可能原因：消息文本格式化失败、键盘构建异常、或 TgOutMessage 对象结构不符合预期。"
            "影响：用户会看到基本的订阅成功消息,但缺少缓存命中或低置信度等额外提示",
            exc_info=True,
        )
        return reply


def _dynamic_reason_message(reason: str, res: Dict[str, Any]) -> Optional[str]:
    if reason in ("share115_rate_limited", "share115_temp_unavailable"):
        return (
            "⏳ 115 分享内容暂时不可用（可能触发频控/网络抖动/接口繁忙）。\n\n"
            "建议：\n- 稍后重试（间隔几分钟）\n- 或降低同时并发操作\n"
            "- 或发链接时同时带上片名/年份 / 直接用 /bind 绑定 TMDB"
        )
    if reason in ("share_code_missing", "empty_url"):
        return "❌ 未能解析 115 分享链接。\n用法：/bind <tmdb_id> <分享链接> 或在消息里写 tmdb:12345"
    if reason == "empty_title":
        filename = str(res.get("filename") or "")
        hint = str(res.get("hint_name") or "")
        message = "⚠️ 已读取 115 分享内容，但无法从名称中提取片名（文件/目录名过短或全是标签）。"
        if filename:
            message += f"\n- 解析文件：{filename}"
        if hint and hint != filename:
            message += f"\n- 解析串：{hint}"
        return (
            message + "\n\n你可以：\n- 直接在消息里带 tmdb:12345\n- 或用 /bind <tmdb_id> <分享链接>"
            "\n- 或改为分享包含片名的最外层文件夹（不要只分享 00001.m2ts 这类文件）"
        )
    if reason == "no_candidates":
        filename = str(res.get("filename") or "")
        title = str(res.get("title") or "")
        year = res.get("year")
        message = "⚠️ 已尝试根据分享内容自动匹配 TMDB，但没有搜到结果。"
        if filename:
            message += f"\n- 解析文件：{filename}"
        if title:
            message += f"\n- 识别标题：{title}{f' ({year})' if year else ''}"
        return (
            message + "\n\n你可以：\n- 在消息里附带 tmdb:12345\n- 或用 /bind <tmdb_id> <分享链接>"
            "\n- 或确认分享的文件/文件夹命名是否包含准确片名（建议带英文名/年份）"
        )
    return None


def _message_for_resolution_reason(reason: str, res: Dict[str, Any]) -> Optional[str]:
    return _STATIC_REASON_MESSAGES.get(reason) or _dynamic_reason_message(reason, res)


def build_share_no_tmdb_fallback_payload(reason: str, res: Dict[str, Any]) -> dict[str, str]:
    message = _message_for_resolution_reason(reason, res) or (
        "⚠️ 识别到 115 分享链接，但无法自动匹配 TMDB。\n请在消息里附带 tmdb:12345，或用 /bind <tmdb_id> <分享链接>"
    )
    return {
        "reply_code": "share_no_tmdb_fallback",
        "message": str(message),
    }


async def _try_auto_subscribe_need_pick_single(
    *,
    chat_id: int,
    user_id: int | None = None,
    processing_id: Optional[int],
    share_url: str,
    res: Dict[str, Any],
    token: str,
    candidates: list[Any],
) -> bool:
    outmsg_cls = _outmsg_module().TgOutMessage
    share_format = _share_format_module()
    share_usecase = _share_usecase_module()
    candidate0 = candidates[0] or {}
    tmdb0 = int(candidate0.get("tmdb_id") or 0)
    if tmdb0 <= 0:
        return False
    media_type0 = str(candidate0.get("media_type") or res.get("media_type") or "movie").strip().lower() or "movie"
    season0 = res.get("season")
    reply = await share_usecase.handle_share_link(
        chat_id,
        tmdb0,
        _build_resolved_share_url(share_url, res),
        user_id=user_id,
        season=int(season0) if season0 is not None else None,
        media_type=media_type0,
        file_sig=None,
        picked=candidate0,
        share_title_hint=str(res.get("share_title") or res.get("filename") or "").strip() or None,
        auto_matched=True,
    )
    share_code = str(res.get("share_code") or "").strip()
    if share_code:
        await _mark_weak_mapping(
            share_code=share_code,
            receive_code=str(res.get("receive_code") or "").strip() or None,
            tmdb_id=int(tmdb0),
            media_type=media_type0,
            title=str(candidate0.get("title") or ""),
            year=share_format._to_int(candidate0.get("year")),
            season=int(season0) if season0 is not None else None,
            confidence=float(candidate0.get("score") or 0.0),
            evidence_title=str(res.get("title") or "") or None,
            evidence_year=share_format._to_int(res.get("year")),
            file_sig=None,
        )
    out = outmsg_cls(
        text=("⚠️ 仅 1 个候选：已自动订阅（弱）。如匹配有误请点下方【纠错】重新选择：\n\n" + str(getattr(reply, "text", reply) or "").strip()).strip(),
        reply_markup={"inline_keyboard": [[{"text": "✏️ 纠错", "callback_data": f"tgp:{token}:e"}]]},
    )
    await _emit_share_message(chat_id=chat_id, processing_id=processing_id, msg=out)
    return True


def _build_need_pick_prompt(token: str, candidates: list[Any], res: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
    pick_ui = _pick_ui_module()
    import html as _html

    filename = str(res.get("filename") or "")
    title = str(res.get("title") or "")
    year = res.get("year")
    season = res.get("season")
    count = len(candidates or [])
    header = (
        "⚠️ 找到了 1 个可能结果，但置信度不足以自动绑定，请确认（会自动绑定该分享码，下次不再询问）："
        if count <= 1
        else f"⚠️ 找到了 {count} 个可能结果，请选一个（会自动绑定该分享码，下次不再询问）："
    )
    if filename:
        header += f"\n- 解析文件：{_html.escape(filename)}"
    if title:
        header += f"\n- 识别标题：{_html.escape(title)}{f' ({_html.escape(str(year))})' if year else ''}"
    if season is not None:
        header += f"\n- 识别季：S{int(season):02d}"

    low_quality = False
    try:
        if isinstance(candidates, list) and candidates:
            top0 = candidates[0] if isinstance(candidates[0], dict) else {}
            low_quality = (float(top0.get("coverage") or 0.0) < 0.35) and (float(top0.get("score") or 0.0) < 0.45)
    except Exception:
        low_quality = False

    if count > 1:
        show_k = 3 if (low_quality and count > 3) else min(count, 8)
        lines = [pick_ui.format_candidate_line(idx, candidate) for idx, candidate in enumerate((candidates or [])[:show_k]) if isinstance(candidate, dict)]
        if lines:
            header += "\n\n" + "\n".join(lines)
    if low_quality:
        header += (
            "\n\n温和说明：当前片名较短/同名较多（或年份线索不稳定），"
            "因此系统无法高置信度自动绑定。上面仅展示最可能的 3 个结果；"
            "下方按钮仍保留更多候选，建议优先点前三个。"
        )
    return header, pick_ui.build_pick_keyboard(token, (candidates or [])[:8])


async def _handle_need_pick_result(
    *,
    chat_id: int,
    user_id: int | None = None,
    processing_id: Optional[int],
    share_url: str,
    res: Dict[str, Any],
) -> bool:
    token = str(res.get("token") or "")
    candidates = res.get("candidates") or []

    try:
        if (
            len(candidates or []) == 1
            and token
            and str(res.get("decision") or "") == "auto_subscribe_weak_single"
            and isinstance(candidates, list)
            and isinstance(candidates[0], dict)
        ):
            if await _try_auto_subscribe_need_pick_single(
                chat_id=chat_id,
                user_id=user_id,
                processing_id=processing_id,
                share_url=share_url,
                res=res,
                token=token,
                candidates=candidates,
            ):
                return True
    except Exception:
        biz.detail(
            "ℹ️ [分享解析]need_pick 单候选自动订阅失败：无法自动处理仅有一个候选项的情况。"
            "可能原因：候选项数据格式异常、订阅创建失败、或消息发送失败。"
            "影响：用户需要手动点击唯一的候选项进行确认,增加操作步骤",
            exc_info=True,
        )
    header, keyboard = _build_need_pick_prompt(token, candidates, res)
    await _emit_share_message(
        chat_id=chat_id,
        processing_id=processing_id,
        msg=header,
        reply_markup=keyboard,
    )
    return True


async def _handle_share_without_tmdb(
    chat_id: int,
    user_id: int,
    share_url: str,
    *,
    hint_text: Optional[str] = None,
    hint_text_raw: Optional[str] = None,
    season_hint: Optional[int] = None,
    edit_message_id: Optional[int] = None,
    share_submit_gateway: Any | None = None,
) -> None:
    return await _submit_workflow_module().handle_share_without_tmdb(
        chat_id,
        user_id,
        share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        season_hint=season_hint,
        edit_message_id=edit_message_id,
        share_submit_gateway=share_submit_gateway,
    )
