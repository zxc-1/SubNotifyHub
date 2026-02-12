from __future__ import annotations

"""Share-flow fallback driver when TMDB id is not explicitly provided.

Split from tg_bot/share_flow_resolve.py (P1-4 refactor).
"""
from core.logging import get_biz_logger
biz = get_biz_logger(__name__)


import asyncio

from typing import Any, Dict, Optional

from .service import (
    TgOutMessage,
    _build_pick_keyboard,
    _format_candidate_line,
    _to_int,
    handle_share_link,
    tg_edit_message_kb,
    tg_send_message,
    tg_send_message_ret,
    upsert_mapping,
)

from .resolve_tmdb import _resolve_tmdb_for_share

from integrations.share115 import build_share_url, pick_share_host_from_url


async def handle_share_without_tmdb(
    chat_id: int,
    user_id: int,
    share_url: str,
    *,
    hint_text: Optional[str] = None,
    season_hint: Optional[int] = None,
) -> None:
    """Public wrapper (used by tg_bot.service)."""
    await _handle_share_without_tmdb(
        chat_id, user_id, share_url, hint_text=hint_text, season_hint=season_hint
    )


async def _handle_share_without_tmdb(
    chat_id: int,
    user_id: int,
    share_url: str,
    *,
    hint_text: Optional[str] = None,
    season_hint: Optional[int] = None,
) -> None:
    """Handle share link when tmdb_id is not explicitly provided (v1.7.19 behavior)."""
    processing_id = await tg_send_message_ret(chat_id, "⏳ 正在解析分享链接并搜索 TMDB…")

    async def _emit(msg: Any, *, reply_markup: Optional[Dict[str, Any]] = None) -> None:
        """Emit a message by editing the processing message when possible.

        Accepts either plain text (str) or TgOutMessage (text + reply_markup).
        """
        text2: str
        kb2 = reply_markup
        if isinstance(msg, TgOutMessage):
            text2 = str(msg.text or "")
            if kb2 is None:
                kb2 = msg.reply_markup
        else:
            text2 = str(msg or "")

        if processing_id:
            try:
                await tg_edit_message_kb(chat_id, processing_id, text2, reply_markup=kb2)
                return
            except Exception:
                biz.detail(
                    "ℹ️ [分享解析]编辑处理中消息失败：无法更新 Telegram 消息内容。"
                    "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                    "影响：用户会看到旧的处理中消息,但不影响实际功能",
                    exc_info=True
                )
        await tg_send_message(chat_id, text2, reply_markup=kb2)

    try:
        res = await _resolve_tmdb_for_share(
            chat_id=chat_id,
            user_id=user_id,
            share_url=share_url,
            hint_text=hint_text,
            season_hint=season_hint,
            explicit_tmdb_id=None,
        )
    except Exception as e:
        # Never leave the user stuck at "正在解析...". Report a concise error and log details.
        biz.fail(
            "❌ [分享解析]处理流程崩溃：分享链接解析过程中发生未预期的异常。"
            "可能原因：网络连接中断、115 API 返回异常数据、TMDB 搜索服务不可用、或代码逻辑错误。"
            "影响：用户无法完成分享订阅,需要重新尝试或联系管理员",
            exc_info=True
        )
        try:
            reason = str(e).strip() or type(e).__name__
        except Exception as e2:
            biz.detail(
                "ℹ️ [分享解析]获取异常信息失败：无法提取异常对象的字符串表示。"
                "可能原因：异常对象的 __str__ 方法本身抛出异常、或异常对象包含不可序列化的数据。"
                "影响：用户会看到异常类型名而非详细错误信息,但不影响错误处理流程",
                error=type(e2).__name__
            )
            reason = type(e).__name__
        if len(reason) > 160:
            reason = reason[:158] + "…"
        await _emit(f"❌ 解析失败：{reason}（已记录日志）")
        return

    if res.get("ok") and res.get("tmdb_id"):
        # Ensure downstream subscription receives a working share URL.
        # If the user pasted a protected share without password, _resolve_tmdb_for_share
        # may have recovered a cached receive_code; rebuild the canonical URL.
        share_url_eff = share_url
        try:
            sc0 = str(res.get("share_code") or "").strip()
            rc0 = str(res.get("receive_code") or "").strip()
            if sc0:
                share_url_eff = build_share_url(sc0, rc0 or None, pick_share_host_from_url(share_url)) or share_url
        except Exception as e:
            biz.detail(
                "ℹ️ [分享解析]构建分享链接失败：无法重新组装带提取码的分享 URL。"
                "可能原因：share_code 格式异常、receive_code 包含非法字符、或 URL 构建函数逻辑错误。"
                "影响：使用原始链接继续处理,如果原始链接缺少提取码可能导致后续访问失败",
                error=type(e).__name__
            )
            share_url_eff = share_url
        tmdb_id = int(res["tmdb_id"])
        season = res.get("season")
        mt = (
            res.get("media_type")
            or (res.get("picked") or {}).get("media_type")
            or ""
        )
        picked = res.get("picked") if isinstance(res.get("picked"), dict) else None
        share_title_hint = str(
            res.get("share_title")
            or res.get("hint_name")
            or res.get("filename")
            or ""
        ).strip()
        file_sig_hint = str(res.get("file_sig") or "").strip() or None


        # Root-fix: For weak auto-picks, always require confirmation BEFORE subscribing.
        # Rationale: weak picks can still be wrong and will create a wrong MediaHelp subscription;
        # correcting afterwards is annoying and can lead to confusing "已存在/404" states.
        try:
            if (res.get("from") == "auto") and (str(res.get("auto_strength") or "") == "weak"):
                token2 = str(res.get("weak_pick_token") or "")
                cands2 = res.get("weak_candidates") or []
                if token2 and isinstance(cands2, list) and cands2:
                    n2 = len(cands2)
                    header = "🤔 自动匹配置信度偏低，请在下方确认后再订阅（会自动绑定该分享码，下次不再询问）："
                    lines = []
                    for i, c in enumerate(cands2[:8]):
                        try:
                            lines.append(_format_candidate_line(i, c))
                        except Exception:
                            biz.detail(
                                "⚠️ [分享解析] 候选项格式化失败：该候选条目将被跳过（不影响其它候选项显示）",
                                exc_info=True,
                            )
                    kb = _build_pick_keyboard(token2, cands2[:8])

                    await _emit("\n".join([header] + (lines or [])), reply_markup=kb)
                    return
        except Exception:
            biz.detail(
                "ℹ️ [分享解析]弱自动匹配确认 UI 失败：无法显示低置信度匹配的确认界面。"
                "可能原因：候选项数据格式异常、键盘构建失败、或 Telegram 消息发送失败。"
                "影响：用户不会看到确认提示,系统会直接使用弱匹配结果,可能导致错误订阅",
                exc_info=True
            )

        reply = await handle_share_link(
            chat_id,
            tmdb_id,
            share_url_eff,
            season=int(season) if season is not None else None,
            media_type=str(mt or ""),
            file_sig=file_sig_hint,
            picked=picked,
            share_title_hint=share_title_hint,
            auto_matched=bool(res.get("from") == "auto"),
        )

        # Post-subscribe UX additions:
        # 1) series_cache marker
        try:
            text0 = getattr(reply, "text", reply)
            text0 = str(text0 or "").strip()
            kb0 = getattr(reply, "reply_markup", None) if isinstance(reply, TgOutMessage) else None

            prefix_lines = []

            if str(res.get("from") or "") == "series_cache":
                prefix_lines.append("✅ 全局剧缓存命中（中英别名）")

            # 单候选弱匹配：不阻塞订阅，但给出低置信度提示 + 纠错按钮
            token2 = str(res.get("weak_pick_token") or "").strip()
            cands2 = res.get("weak_candidates") or []
            if (
                str(res.get("from") or "") == "auto"
                and str(res.get("auto_strength") or "") == "weak"
                and token2
                and isinstance(cands2, list)
                and len(cands2) <= 1
            ):
                # Ensure the persisted share->tmdb mapping stays "weak" (low confidence).
                try:
                    sc0 = str(res.get("share_code") or "").strip()
                    rc0 = str(res.get("receive_code") or "").strip() or None
                    if sc0:
                        await asyncio.to_thread(
                            upsert_mapping,
                            share_code=sc0,
                            receive_code=rc0,
                            tmdb_id=int(tmdb_id),
                            media_type=str(mt or (picked or {}).get("media_type") or "movie"),
                            title=str((picked or {}).get("title") or ""),
                            year=_to_int((picked or {}).get("year")),
                            season=int(season) if season is not None else None,
                            strength="weak",
                            confidence=float((picked or {}).get("score") or 0.0),
                            evidence_title=str(res.get("share_title") or "") or None,
                            evidence_year=None,
                            file_sig=file_sig_hint,
                        )
                except Exception:
                    biz.detail(
                        "ℹ️ [分享解析]单候选弱映射保持弱失败：无法将低置信度的 TMDB 映射标记为弱匹配。"
                        "可能原因：数据库写入失败、share_code 格式异常、或映射表锁定冲突。"
                        "影响：该映射可能被标记为强匹配,导致后续自动识别时过度自信",
                        exc_info=True
                    )

                prefix_lines.insert(0, "⚠️ 单候选自动匹配（置信度偏低）。如匹配有误请点下方【纠错】重新选择。")

                corr_row = [{"text": "✏️ 纠错", "callback_data": f"tgp:{token2}:e"}]
                if isinstance(kb0, dict) and isinstance(kb0.get("inline_keyboard"), list):
                    kb = {"inline_keyboard": [corr_row] + list(kb0.get("inline_keyboard") or [])}
                else:
                    kb = {"inline_keyboard": [corr_row]}
                kb0 = kb

            if prefix_lines:
                text0 = ("\n".join(prefix_lines) + ("\n\n" + text0 if text0 else "")).strip()

            reply = TgOutMessage(text=text0, reply_markup=kb0)
        except Exception:
            biz.detail(
                "ℹ️ [分享解析]订阅后通知/标记注入失败：无法在订阅成功消息中添加额外提示信息。"
                "可能原因：消息文本格式化失败、键盘构建异常、或 TgOutMessage 对象结构不符合预期。"
                "影响：用户会看到基本的订阅成功消息,但缺少缓存命中或低置信度等额外提示",
                exc_info=True
            )
        await _emit(reply)
        return

    reason = str(res.get("reason") or "")
    if reason == "need_pick":
        token = str(res.get("token") or "")
        cands = res.get("candidates") or []
        fname = str(res.get("filename") or "")
        title = str(res.get("title") or "")
        year = res.get("year")
        season = res.get("season")
        n = len(cands or [])

        # UX: single-candidate case — auto-subscribe with a low-confidence notice + correction button.
        # This avoids forcing the user to click the only option, while still providing an escape hatch.
        try:
            if n == 1 and token and isinstance(cands, list) and isinstance(cands[0], dict):
                c0 = cands[0] or {}
                tmdb0 = int(c0.get("tmdb_id") or 0)
                if tmdb0 > 0:
                    mt0 = str(c0.get("media_type") or res.get("media_type") or "movie").strip().lower() or "movie"
                    season0 = res.get("season")
                    share_url_eff2 = share_url
                    try:
                        sc0 = str(res.get("share_code") or "").strip()
                        rc0 = str(res.get("receive_code") or "").strip()
                        if sc0:
                            share_url_eff2 = build_share_url(sc0, rc0 or None, pick_share_host_from_url(share_url)) or share_url
                    except (ValueError, TypeError) as e:
                        biz.detail(
                            "ℹ️ [分享解析]构建分享链接失败：无法重新组装带提取码的分享 URL。"
                            "可能原因：share_code 格式异常、receive_code 包含非法字符、或 URL 构建函数逻辑错误。"
                            "影响：使用原始链接继续处理,如果原始链接缺少提取码可能导致后续访问失败",
                            share_code=sc0 if 'sc0' in locals() else 'N/A',
                            error=type(e).__name__
                        )
                        share_url_eff2 = share_url
                    reply2 = await handle_share_link(
                        chat_id,
                        tmdb0,
                        share_url_eff2,
                        season=int(season0) if season0 is not None else None,
                        media_type=mt0,
                        file_sig=None,
                        picked=c0,
                        share_title_hint=str(res.get("share_title") or res.get("filename") or "").strip() or None,
                        auto_matched=True,
                    )

                    # Keep the mapping weak (low confidence) even if handle_share_link persisted a default strong row.
                    try:
                        sc0 = str(res.get("share_code") or "").strip()
                        rc0 = str(res.get("receive_code") or "").strip() or None
                        if sc0:
                            await asyncio.to_thread(
                                upsert_mapping,
                                share_code=sc0,
                                receive_code=rc0,
                                tmdb_id=int(tmdb0),
                                media_type=mt0,
                                title=str(c0.get("title") or ""),
                                year=_to_int(c0.get("year")),
                                season=int(season0) if season0 is not None else None,
                                strength="weak",
                                confidence=float(c0.get("score") or 0.0),
                                evidence_title=str(res.get("title") or "") or None,
                                evidence_year=_to_int(res.get("year")),
                                file_sig=None,
                            )
                    except Exception:
                        biz.detail(
                        "ℹ️ [分享解析]need_pick 单候选自动弱 upsert 失败：无法保存单候选自动订阅的弱映射。"
                        "可能原因：数据库写入失败、映射参数格式异常、或数据库连接中断。"
                        "影响：该映射可能被标记为强匹配或未保存,导致后续识别行为不一致",
                        exc_info=True
                    )

                    notice = "⚠️ 仅找到 1 个候选，已自动订阅（置信度偏低）。如匹配有误请点下方【纠错】重新选择："
                    kb = {"inline_keyboard": [[{"text": "✏️ 纠错", "callback_data": f"tgp:{token}:e"}]]}
                    text2 = getattr(reply2, "text", reply2)
                    out = TgOutMessage(text=(notice + "\n\n" + str(text2 or "").strip()).strip(), reply_markup=kb)
                    await _emit(out)
                    return
        except Exception:
            biz.detail(
                "ℹ️ [分享解析]need_pick 单候选自动订阅失败：无法自动处理仅有一个候选项的情况。"
                "可能原因：候选项数据格式异常、订阅创建失败、或消息发送失败。"
                "影响：用户需要手动点击唯一的候选项进行确认,增加操作步骤",
                exc_info=True
            )
        if n <= 1:
            header = "⚠️ 找到了 1 个可能结果，但置信度不足以自动绑定，请确认（会自动绑定该分享码，下次不再询问）："
        else:
            header = f"⚠️ 找到了 {n} 个可能结果，请选一个（会自动绑定该分享码，下次不再询问）："
        # The candidate lines may include HTML anchors; escape dynamic text to keep HTML parse_mode safe.
        import html as _html
        if fname:
            header += f"\n- 解析文件：{_html.escape(fname)}"
        if title:
            y_txt = f" ({_html.escape(str(year))})" if year else ""
            header += f"\n- 识别标题：{_html.escape(title)}{y_txt}"
        if season is not None:
            header += f"\n- 识别季：S{int(season):02d}"

        # Avoid duplicate display when there is only ONE candidate: keep the keyboard button only.
        # P2 root-fix: when candidates are low-quality/noisy, only display the top 3 lines,
        # but keep the buttons (up to 8) for full choice.
        lines = []

        lowq = False
        try:
            if isinstance(cands, list) and cands:
                top0 = cands[0] if isinstance(cands[0], dict) else {}
                cov0 = float(top0.get("coverage") or 0.0)
                sc0 = float(top0.get("score") or 0.0)
                lowq = (cov0 < 0.35) and (sc0 < 0.45)
        except Exception:
            lowq = False

        show_k = 3 if (lowq and n > 3) else min(n, 8)

        if n > 1:
            for i, c in enumerate((cands or [])[:show_k]):
                if isinstance(c, dict):
                    lines.append(_format_candidate_line(i, c))
            if lines:
                header += "\n\n" + "\n".join(lines)

        if lowq:
            header += (
                "\n\n"
                "温和说明：当前片名较短/同名较多（或年份线索不稳定），因此系统无法高置信度自动绑定。"
                "上面仅展示最可能的 3 个结果；下方按钮仍保留更多候选，建议优先点前三个。"
            )

        kb = _build_pick_keyboard(token, (cands or [])[:8])
        await _emit(header, reply_markup=kb)
        return

    if reason == "share115_temp_unavailable":
        await _emit(
            "⚠️ 识别到 115 分享链接，但当前无法读取分享内容（可能触发 115 风控/限流，或需要有效 CLOUD115_COOKIE）。\n\n"
            "建议：\n"
            "- 稍后再试（通常几分钟到几十分钟会恢复）\n"
            "- 配置/更新 CLOUD115_COOKIE 后重试\n"
            "- 或发链接时同时带上片名/年份（例如：沙丘2 2024 + 链接）\n"
            "- 或直接附带 tmdb:12345 / 用 /bind <tmdb_id> <分享链接>",
        )
        return

    if reason == "share_evidence_incomplete":
        await _emit(
            "⚠️ 已读取 115 分享内容，但从文件/目录名中无法得到足够的片名信息（命名过短/全是标签/仅数字）。\n\n"
            "建议：\n"
            "- 分享包含片名的最外层文件夹（不要只分享 00001.m2ts 这类文件）\n"
            "- 或发链接时同时带上片名/年份\n"
            "- 或直接附带 tmdb:12345 / 用 /bind 绑定",
        )
        return


    if reason in ("share115_permission",):
        await _emit(
            "⚠️ 识别到 115 分享链接，但当前账号无法读取分享内容（需要登录/无权限）。\n\n"
            "建议：\n"
            "- 先用 /account 检查并完成 115 登录（cookie 过期也会这样）\n"
            "- 或换一个公开可访问的分享链接测试\n"
            "- 或发链接时同时带上片名/年份\n"
            "- 或直接附带 tmdb:12345 / 用 /bind <tmdb_id> <分享链接>",
        )
        return

    if reason in ("share115_bad_code",):
        await _emit(
            "⚠️ 识别到 115 分享链接，但提取码/访问码可能不正确，导致无法读取目录内容。\n\n"
            "建议：\n"
            "- 确认链接里的 password=xxxx 是否正确（注意复制是否缺字/多符号）\n"
            "- 或重新生成分享链接并再试一次\n"
            "- 或直接附带 tmdb:12345 / 用 /bind <tmdb_id> <分享链接>",
        )
        return

    if reason in ("share115_expired",):
        await _emit(
            "⚠️ 识别到 115 分享链接，但分享可能已失效/被取消/不存在，无法读取内容。\n\n"
            "建议：\n"
            "- 让对方重新生成分享链接（并确认提取码）\n"
            "- 或直接附带 tmdb:12345 / 用 /bind <tmdb_id> <分享链接>",
        )
        return

    if reason in ("share115_rate_limited", "share115_temp_unavailable"):
        await _emit(
            "⏳ 115 分享内容暂时不可用（可能触发频控/网络抖动/接口繁忙）。\n\n"
            "建议：\n"
            "- 稍后重试（间隔几分钟）\n"
            "- 或降低同时并发操作\n"
            "- 或发链接时同时带上片名/年份 / 直接用 /bind 绑定 TMDB",
        )
        return

    if reason in ("share115_read_failed",):
        await _emit(
            "⚠️ 识别到 115 分享链接，但未能读取到目录/文件列表（可能权限/失效/风控）。\n\n"
            "建议：\n"
            "- 用 /account 检查 115 登录状态\n"
            "- 确认提取码正确\n"
            "- 或发链接时同时带上片名/年份 / 直接用 /bind 绑定 TMDB",
        )
        return

    if reason in ("no_hints",):
        await _emit(
            "⚠️ 识别到 115 分享链接，但无法从链接本身拿到片名（且读取分享内容失败/需要权限）。\n"
            "建议：\n"
            "- 发链接时同时带上片名/年份（例如：沙丘2 2024 + 链接）\n"
            "- 或直接附带 tmdb:12345 / 用 /bind <tmdb_id> <分享链接>",
        )
        return

    if reason in ("share_code_missing", "empty_url"):
        await _emit(
            "❌ 未能解析 115 分享链接。\n用法：/bind <tmdb_id> <分享链接> 或在消息里写 tmdb:12345"
        )
        return

    if reason == "no_tmdb_api_key":
        await _emit(
            "⚠️ 已识别到 115 分享链接，但当前未配置 TMDB_API_KEY（TMDB v3 API Key），因此无法自动搜索匹配。\n\n"
            "你可以：\n"
            "- 配置 TMDB_API_KEY 后重试\n"
            "- 或直接在消息里附带 tmdb:12345 / 用 /bind <tmdb_id> <分享链接>",
        )
        return

    if reason == "empty_title":
        fname = str(res.get("filename") or "")
        hint = str(res.get("hint_name") or "")
        msg = "⚠️ 已读取 115 分享内容，但无法从名称中提取片名（文件/目录名过短或全是标签）。"
        if fname:
            msg += f"\n- 解析文件：{fname}"
        if hint and hint != fname:
            msg += f"\n- 解析串：{hint}"
        msg += (
            "\n\n你可以：\n"
            "- 直接在消息里带 tmdb:12345\n"
            "- 或用 /bind <tmdb_id> <分享链接>\n"
            "- 或改为分享包含片名的最外层文件夹（不要只分享 00001.m2ts 这类文件）"
        )
        await _emit(msg)
        return

    if reason == "no_candidates":
        fname = str(res.get("filename") or "")
        title = str(res.get("title") or "")
        year = res.get("year")
        msg = "⚠️ 已尝试根据分享内容自动匹配 TMDB，但没有搜到结果。"
        if fname:
            msg += f"\n- 解析文件：{fname}"
        if title:
            msg += f"\n- 识别标题：{title}{f' ({year})' if year else ''}"
        msg += (
            "\n\n你可以：\n"
            "- 在消息里附带 tmdb:12345\n"
            "- 或用 /bind <tmdb_id> <分享链接>\n"
            "- 或确认分享的文件/文件夹命名是否包含准确片名（建议带英文名/年份）"
        )
        await _emit(msg)
        return

    if reason == "no_video_found":
        await _emit(
            "⚠️ 读取到 115 分享，但没有识别到视频文件。\n"
            "可能原因：\n"
            "- 分享的是蓝光/BDMV 目录，视频在更深层级\n"
            "- 分享内容为空或仅包含非视频文件\n\n"
            "建议：分享包含片名的最外层文件夹，或在消息里附带 tmdb:12345 / 用 /bind 绑定。",
        )
        return

    await _emit(
        "⚠️ 识别到 115 分享链接，但无法自动匹配 TMDB。\n请在消息里附带 tmdb:12345，或用 /bind <tmdb_id> <分享链接>"
    )
