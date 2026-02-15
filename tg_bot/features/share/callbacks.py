"""Share-link callback/command handlers (split from tg_bot/share_flow.py)."""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from core.logging import get_biz_logger
from settings.timeouts import TimeoutCategory, get_timeout

from ...common.callback_guard import CALLBACK_GUARD
from ...common.pick_ui import build_pick_keyboard, format_candidate_line
from .service import (
    CB_PREFIX,
    Share115Client,
    _to_int,
    build_subscribe_payload,
    compute_share_file_sig,
    create_mediahelp_sub_task,
    delete_mapping,
    delete_pending_choice,
    fetch_tmdb_detail,
    get_mapping,
    get_pending_choice,
    get_settings,
    handle_share_link,
    have_token,
    init_db,
    make_series_fingerprints,
    make_title_fingerprint,
    parse_share_url,
    resolve_best_video_for_share,
    tg_answer_callback,
    tg_clear_keyboard,
    tg_edit_message_kb,
    tg_send_message,
    upsert_mapping,
    upsert_series_mapping,
    upsert_title_mapping,
)

biz = get_biz_logger(__name__)


async def process_pick_callback(cb: Dict[str, Any]) -> None:
    """Handle callback queries whose data starts with CB_PREFIX."""

    data = str(cb.get("data") or "").strip()
    cbid = str(cb.get("id") or "").strip()
    msg = cb.get("message") or {}
    chat = (msg or {}).get("chat") or {}
    frm = cb.get("from") or {}
    chat_id = int((chat or {}).get("id") or 0)
    user_id = int((frm or {}).get("id") or 0)
    message_id = int((msg or {}).get("message_id") or 0)

    if not data.startswith(CB_PREFIX):
        await tg_answer_callback(cbid, "已忽略")
        return

    try:
        rest = data[len(CB_PREFIX) :]
        tok, idx_s = rest.split(":", 1)
    except (ValueError, IndexError) as e:
        biz.detail(
            "ℹ️ [回调处理]回调参数解析失败：无法从回调数据中提取 token 和索引。"
            "可能原因：回调数据格式不符合预期、分隔符缺失、或数据被截断。"
            "影响：用户点击按钮后会看到'参数错误'提示,需要重新发送分享链接",
            data=data,
            error=type(e).__name__,
        )
        await tg_answer_callback(cbid, "参数错误")
        return

    # Optional cancel compatibility (newer keyboards may include ...:x)
    if idx_s == "x":
        guard_key = f"sharepick_cancel:{chat_id}:{message_id}:{tok}"
        async with CALLBACK_GUARD.guard(guard_key, ttl_sec=30.0) as ok:
            if not ok:
                await tg_answer_callback(cbid, "处理中，请勿重复点击")
                return

            await asyncio.to_thread(init_db)
            item = await asyncio.to_thread(get_pending_choice, tok)
            if not item:
                await tg_answer_callback(cbid, "已过期")
                try:
                    await tg_clear_keyboard(chat_id, message_id)
                except Exception as e:
                    biz.detail(
                        "ℹ️ [回调处理]清除键盘失败：无法移除 Telegram 消息的内联键盘。"
                        "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                        "影响：用户会看到旧的按钮界面,但不影响取消操作本身",
                        chat_id=chat_id,
                        error=type(e).__name__,
                    )
                return
            if int(item.get("chat_id") or 0) != chat_id or int(item.get("user_id") or 0) != user_id:
                await tg_answer_callback(cbid, "无权限")
                return

            # Make cancel idempotent: delete first under guard so concurrent
            # callbacks won't race on the same pending token.
            await asyncio.to_thread(delete_pending_choice, tok)

        await tg_answer_callback(cbid, "已取消")
        try:
            await tg_clear_keyboard(chat_id, message_id)
        except Exception as e:
            biz.detail(
                "ℹ️ [回调处理]清除键盘失败：无法移除 Telegram 消息的内联键盘。"
                "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                "影响：用户会看到旧的按钮界面,但不影响取消操作",
                chat_id=chat_id,
                error=type(e).__name__,
            )
        try:
            await tg_edit_message_kb(chat_id, message_id, "❌ 已取消", reply_markup={"inline_keyboard": []})
        except Exception as e:
            biz.detail(
                "ℹ️ [回调处理]编辑消息失败：无法更新 Telegram 消息内容和键盘。"
                "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                "影响：用户可能看不到'已取消'提示,但取消操作已生效",
                chat_id=chat_id,
                message_id=message_id,
                error=type(e).__name__,
            )
        return

    # Correction entry: render the pick list without committing yet.
    # callback_data: tgp:<token>:e
    if idx_s == "e":
        await asyncio.to_thread(init_db)
        item = await asyncio.to_thread(get_pending_choice, tok)
        if not item:
            await tg_answer_callback(cbid, "已过期")
            try:
                await tg_clear_keyboard(chat_id, message_id)
            except Exception as e:
                biz.detail(
                    "ℹ️ [回调处理]清除键盘失败：无法移除 Telegram 消息的内联键盘。"
                    "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                    "影响：用户会看到旧的按钮界面,但不影响纠错操作",
                    chat_id=chat_id,
                    message_id=message_id,
                    error=type(e).__name__,
                )
            return
        if int(item.get("chat_id") or 0) != chat_id or int(item.get("user_id") or 0) != user_id:
            await tg_answer_callback(cbid, "无权限")
            return

        cands = item.get("candidates") or []
        if not isinstance(cands, list) or not cands:
            await tg_answer_callback(cbid, "无候选")
            return

        header = "✏️ 纠错：请选择正确条目（会更新绑定，并用于下次自动识别）"
        lines = []
        for i, c in enumerate(cands[:8]):
            if isinstance(c, dict):
                try:
                    lines.append(format_candidate_line(i, c))
                except Exception as e:
                    biz.detail(
                        "ℹ️ [回调处理]格式化候选项失败：无法将 TMDB 候选结果转换为显示文本。"
                        "可能原因：候选项数据结构不完整、标题包含特殊字符、或格式化函数逻辑错误。"
                        "影响：该候选项不会显示在纠错列表中,用户可能无法看到所有可选项",
                        index=i,
                        error=type(e).__name__,
                    )
        text = "\n".join([header] + (lines or []))
        kb = build_pick_keyboard(tok, cands[:8])

        await tg_answer_callback(cbid, "请选择")
        try:
            await tg_edit_message_kb(chat_id, message_id, text, kb)
        except Exception as e:
            biz.detail(
                "ℹ️ [回调处理]编辑消息失败：无法更新 Telegram 消息内容和键盘。"
                "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                "影响：尝试发送新消息显示纠错选项,用户体验略有影响",
                chat_id=chat_id,
                message_id=message_id,
                error=type(e).__name__,
            )
            await tg_send_message(chat_id, text, reply_markup=kb)
        return

    try:
        idx = int(idx_s)
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ [回调处理]索引解析失败：无法将回调数据中的索引转换为整数。"
            "可能原因：索引格式不正确、包含非数字字符、或数据类型异常。"
            "影响：用户点击按钮后会看到'参数错误'提示,需要重新选择",
            value=idx_s,
            error=type(e).__name__,
        )
        await tg_answer_callback(cbid, "参数错误")
        return

    # Idempotency guard: users can click repeatedly and callbacks may arrive concurrently.
    # We delete the pending token early (under guard) so duplicated callbacks don't race
    # and accidentally commit twice (e.g. double subscription creation).
    guard_key = f"sharepick_commit:{chat_id}:{message_id}:{tok}"
    async with CALLBACK_GUARD.guard(guard_key, ttl_sec=60.0) as ok:
        if not ok:
            await tg_answer_callback(cbid, "处理中，请勿重复点击")
            return

        await asyncio.to_thread(init_db)
        item = await asyncio.to_thread(get_pending_choice, tok)
        if not item:
            await tg_answer_callback(cbid, "已过期")
            try:
                await tg_clear_keyboard(chat_id, message_id)
            except Exception as e:
                biz.detail(
                    "ℹ️ [回调处理]清除键盘失败：无法移除 Telegram 消息的内联键盘。"
                    "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                    "影响：用户会看到旧的按钮界面,但不影响选择操作",
                    chat_id=chat_id,
                    message_id=message_id,
                    error=type(e).__name__,
                )
            return
        if int(item.get("chat_id") or 0) != chat_id or int(item.get("user_id") or 0) != user_id:
            await tg_answer_callback(cbid, "无权限")
            return

        cands = item.get("candidates") or []
        if not isinstance(cands, list) or idx < 0 or idx >= len(cands):
            await tg_answer_callback(cbid, "选项不存在")
            return

        c = cands[idx] or {}
        try:
            tmdb_id = int(c.get("tmdb_id"))
        except (ValueError, TypeError, KeyError) as e:
            biz.warning(
                "⚠️ [回调处理]TMDB ID 无效：无法从候选项中提取有效的 TMDB ID。"
                "可能原因：候选项数据结构不完整、TMDB ID 缺失、或数据类型错误。"
                "影响：用户点击该选项后会看到'选项无效'提示,需要选择其他候选项",
                candidate=str(c),
                error=type(e).__name__,
            )
            await tg_answer_callback(cbid, "选项无效")
            return

        # Freeze the payload before deleting pending state.
        item0 = dict(item)
        share_url = str(item0.get("share_url") or "").strip()
        share_code = str(item0.get("share_code") or "").strip()
        receive_code = str(item0.get("receive_code") or "").strip()
        season = item0.get("season")

        # Remove the pending token first to prevent double-commit.
        await asyncio.to_thread(delete_pending_choice, tok)

    # Everything after this point should NEVER bubble exceptions to the polling loop,
    # otherwise the user will only see a generic "内部错误" notice.
    try:
        # Use the frozen snapshot captured under guard (see above).
        item = item0  # type: ignore
        file_sig = None
        try:
            if share_code:
                s = get_settings()
                cookie = str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()
                async with Share115Client(cookie=cookie) as cl:
                    best = await asyncio.wait_for(
                        resolve_best_video_for_share(cl, share_code=share_code, receive_code=receive_code),
                        timeout=get_timeout(TimeoutCategory.TG_API),
                    )
                if isinstance(best, dict) and best.get("ok"):
                    file_sig = compute_share_file_sig(share_code=share_code, receive_code=receive_code, best=best)
        except Exception:
            biz.detail(
                "ℹ️ [回调处理]计算文件签名失败：无法为分享链接生成唯一标识。"
                "可能原因：分享链接已失效、网络连接异常、或文件列表获取失败。"
                "影响：无法检测分享内容是否变化,可能导致绑定到错误的文件",
                exc_info=True,
            )

        # Token binding guard: if the share content changed after we generated the pick list,
        # the stored token might point to stale candidates. In that case, ask the user to re-resolve.
        try:
            expected_sig = str(item.get("file_sig") or "").strip()
        except Exception as e:
            biz.detail(
                "ℹ️ [回调处理]获取文件签名失败：无法从待选项中提取文件签名。"
                "可能原因：数据结构异常、字典键缺失、或数据类型转换错误。"
                "影响：无法验证分享内容是否变化,使用空签名继续处理",
                error=type(e).__name__,
            )
            expected_sig = ""

        def _sig_eq(a: str, b: str) -> bool:
            a0 = str(a or "").strip()
            b0 = str(b or "").strip()
            if not a0 or not b0:
                return False
            if a0.startswith("v2:") and b0.startswith("v2:"):
                # v2:<content_hash>:<share_code>, compare content_hash only.
                try:
                    return a0.split(":", 2)[1] == b0.split(":", 2)[1]
                except (IndexError, ValueError) as e:
                    biz.detail(
                        "ℹ️ [回调处理]签名比较失败：无法比较两个文件签名的内容哈希部分。"
                        "可能原因：签名格式不符合预期、分隔符缺失、或索引越界。"
                        "影响：回退到完整签名比较,可能导致误判分享内容变化",
                        a=a0,
                        b=b0,
                        error=type(e).__name__,
                    )
                    return a0 == b0
            return a0 == b0

        if expected_sig and file_sig and (not _sig_eq(expected_sig, file_sig)):
            await tg_answer_callback(cbid, "分享内容已变化，请重新识别")
            try:
                await tg_clear_keyboard(chat_id, message_id)
            except Exception as e:
                biz.detail(
                    "ℹ️ [回调处理]清除键盘失败：无法移除 Telegram 消息的内联键盘。"
                    "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                    "影响：用户会看到旧的按钮界面,但不影响内容变化提示",
                    chat_id=chat_id,
                    message_id=message_id,
                    error=type(e).__name__,
                )
            try:
                await tg_edit_message_kb(
                    chat_id,
                    message_id,
                    "⚠️ 分享内容已变化/已过期（文件列表已不同）。\n\n请重新发送分享链接进行识别，然后再选择。",
                    reply_markup={"inline_keyboard": []},
                )
            except Exception as e:
                biz.detail(
                    "ℹ️ [回调处理]编辑消息失败：无法更新 Telegram 消息内容和键盘。"
                    "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                    "影响：用户会看到旧的消息内容,但不影响取消操作本身",
                    chat_id=chat_id,
                    error=type(e).__name__,
                )
            return

        await tg_answer_callback(cbid, "已选择")

        # quick subscribe flow (from /s)
        if share_url.startswith("quick_sub:"):
            if not have_token() and not str(getattr(get_settings(), "MEDIAHELP_TOKEN", "") or "").strip():
                reply = "❌ 未配置 MediaHelp TOKEN，无法创建订阅"
            else:
                kw = str(share_url[len("quick_sub:") :] or "").strip()
                p = await build_subscribe_payload(
                    tmdbid=tmdb_id,
                    name=(c.get("title") if isinstance(c, dict) else None),
                    type=(c.get("media_type") if isinstance(c, dict) else None),
                    year=(c.get("year") if isinstance(c, dict) else None),
                    season=(int(season) if season is not None else None),
                    source_tag="🔍 搜索订阅",
                    source_label="关键词",
                    source_value=kw,
                )
                ok, detail = await create_mediahelp_sub_task(p)
                if ok:
                    extra = f"\n- 季：S{int(season):02d}" if season is not None else ""
                    reply = f"✅ 已创建订阅\n- TMDB：{tmdb_id}{extra}\n- 标题：{p.name or ''}"
                else:
                    reply = f"⚠️ 创建订阅失败：{detail}"
            try:
                await tg_clear_keyboard(chat_id, message_id)
            except Exception as e:
                biz.detail(
                    "ℹ️ [回调处理]清除键盘失败：无法移除 Telegram 消息的内联键盘。"
                    "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                    "影响：用户会看到旧的按钮界面,但不影响订阅创建结果显示",
                    chat_id=chat_id,
                    message_id=message_id,
                    error=type(e).__name__,
                )
            try:
                await tg_edit_message_kb(chat_id, message_id, reply, reply_markup={"inline_keyboard": []})
            except Exception as e:
                biz.detail(
                    "ℹ️ [回调处理]编辑消息失败：无法更新 Telegram 消息内容和键盘。"
                    "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                    "影响：尝试发送新消息显示订阅结果,用户体验略有影响",
                    chat_id=chat_id,
                    message_id=message_id,
                    error=type(e).__name__,
                )
                await tg_send_message(chat_id, reply)
            return

        # share flow
        await asyncio.to_thread(
            upsert_mapping,
            share_code=share_code,
            receive_code=receive_code,
            tmdb_id=tmdb_id,
            media_type=str(c.get("media_type") or "movie"),
            title=str(c.get("title") or ""),
            year=_to_int(c.get("year")),
            season=int(season) if season is not None else None,
            strength="strong",
            confidence=1.0,
            evidence_title=str(c.get("title") or "") or "",
            evidence_year=_to_int(c.get("year")),
            file_sig=file_sig,
        )

        # Learn title fingerprint -> tmdb mapping (across share codes)
        try:
            ev_title = str((item.get("evidence_title") or c.get("title") or "").strip())
            ev_year = _to_int(item.get("evidence_year")) if item.get("evidence_year") is not None else _to_int(c.get("year"))
            ev_mt = str((item.get("evidence_media_type") or c.get("media_type") or "movie").strip().lower() or "movie")
            ev_season = int(season) if season is not None else None
            if ev_title:
                fp1 = make_title_fingerprint(ev_title, ev_year, ev_mt, ev_season)
                await asyncio.to_thread(
                    upsert_title_mapping,
                    fp=fp1,
                    tmdb_id=int(tmdb_id),
                    media_type=ev_mt,
                    title=str(c.get("title") or ""),
                    year=ev_year,
                    season=ev_season,
                    confidence=1.0,
                    source="manual",
                )
                if ev_season is not None:
                    fp2 = make_title_fingerprint(ev_title, ev_year, ev_mt, None)
                    await asyncio.to_thread(
                        upsert_title_mapping,
                        fp=fp2,
                        tmdb_id=int(tmdb_id),
                        media_type=ev_mt,
                        title=str(c.get("title") or ""),
                        year=ev_year,
                        season=None,
                        confidence=1.0,
                        source="manual",
                    )
        except Exception:
            biz.detail(
                "ℹ️ [回调处理]标题映射 upsert 失败：无法保存标题到 TMDB ID 的映射关系。"
                "可能原因：数据库连接异常、数据格式错误、或写入权限不足。"
                "影响：下次遇到相同标题时无法自动识别,需要用户重新选择",
                exc_info=True,
            )

        # Learn global TV series mapping (across different share codes/sources)
        try:
            ev_title2 = str((item.get("evidence_title") or c.get("title") or "").strip())
            ev_year2 = item.get("evidence_year") if item.get("evidence_year") is not None else c.get("year")
            ev_mt2 = str((item.get("evidence_media_type") or c.get("media_type") or "movie").strip().lower() or "movie")
            if ev_mt2 == "tv" and ev_title2:
                # Cross-language enrichment (zh-CN + en-US): make sure a show picked once can be
                # recognized later even if the user shares it in another language.
                det_zh = await fetch_tmdb_detail(int(tmdb_id), prefer_media_type="tv")
                det_en = await fetch_tmdb_detail(int(tmdb_id), prefer_media_type="tv", language="en-US", region="US")
                year_pref = None
                for det in (det_zh, det_en):
                    if isinstance(det, dict) and det.get("year") is not None:
                        try:
                            year_pref = int(det.get("year"))
                            break
                        except (ValueError, TypeError) as e:
                            biz.detail(
                                "ℹ️ [回调处理]年份解析失败：无法将 TMDB 详情中的年份转换为整数。"
                                "可能原因：年份格式不正确、包含非数字字符、或数据类型异常。"
                                "影响：使用其他来源的年份或跳过年份信息",
                                value=det.get("year"),
                                error=type(e).__name__,
                            )
                            year_pref = None
                if year_pref is None and ev_year2 is not None:
                    try:
                        year_pref = int(ev_year2)
                    except (ValueError, TypeError) as e:
                        biz.detail(
                            "ℹ️ [回调处理]年份解析失败：无法将证据年份转换为整数。"
                            "可能原因：年份格式不正确、包含非数字字符、或数据类型异常。"
                            "影响：剧集映射将不包含年份信息,可能影响识别准确性",
                            value=ev_year2,
                            error=type(e).__name__,
                        )
                        year_pref = None

                titles_for_keys = []
                for t in (ev_title2, str(c.get("title") or "").strip()):
                    if t:
                        titles_for_keys.append(t)
                for det in (det_zh, det_en):
                    if isinstance(det, dict):
                        for k in ("title", "original_title"):
                            v = str(det.get(k) or "").strip()
                            if v:
                                titles_for_keys.append(v)

                seen_t = set()
                uniq_titles = []
                for t in titles_for_keys:
                    if t not in seen_t:
                        seen_t.add(t)
                        uniq_titles.append(t)

                for t in uniq_titles:
                    for sk in make_series_fingerprints(t, year_pref):
                        await asyncio.to_thread(
                            upsert_series_mapping,
                            sk=sk,
                            tmdb_id=int(tmdb_id),
                            media_type="tv",
                            title=str(c.get("title") or ""),
                            year=year_pref,
                            confidence=1.0,
                            source="manual",
                        )
        except Exception:
            biz.detail(
                "ℹ️ [回调处理]剧集映射 upsert 失败：无法保存剧集标题到 TMDB ID 的映射关系。"
                "可能原因：数据库连接异常、数据格式错误、或写入权限不足。"
                "影响：下次遇到相同剧集时无法自动识别,需要用户重新选择",
                exc_info=True,
            )

        reply2 = await handle_share_link(
            chat_id,
            tmdb_id,
            share_url,
            season=int(season) if season is not None else None,
            media_type=str(c.get("media_type") or ""),
            file_sig=file_sig,
            picked=(c if isinstance(c, dict) else None),
            auto_matched=False,
        )

        # handle_share_link returns TgOutMessage. Use .text / .reply_markup instead of dataclass repr.
        header = f"✅ 已选择：{c.get('title') or tmdb_id}"
        body = (getattr(reply2, "text", "") or "").strip()
        final_text = header + (("\n\n" + body) if body else "")
        final_kb = getattr(reply2, "reply_markup", None)

        # Always clear the previous pick keyboard when finishing the flow.
        if final_kb is None:
            final_kb = {"inline_keyboard": []}

        try:
            try:
                await tg_clear_keyboard(chat_id, message_id)
            except Exception as e:
                biz.detail(
                    "ℹ️ [回调处理]清除键盘失败：无法移除 Telegram 消息的内联键盘。"
                    "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                    "影响：用户会看到旧的按钮界面,但不影响最终结果显示",
                    chat_id=chat_id,
                    message_id=message_id,
                    error=type(e).__name__,
                )
            await tg_edit_message_kb(chat_id, message_id, final_text, final_kb)
        except Exception as e:
            biz.detail(
                "ℹ️ [回调处理]编辑消息失败：无法更新 Telegram 消息内容和键盘。"
                "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                "影响：尝试发送新消息显示处理结果,用户体验略有影响",
                chat_id=chat_id,
                message_id=message_id,
                error=type(e).__name__,
            )
            await tg_send_message(chat_id, final_text, reply_markup=final_kb)

    except Exception as e:
        biz.fail("选择回调处理失败", exc_info=True)
        reason = str(e).strip() or type(e).__name__
        if len(reason) > 160:
            reason = reason[:158] + "…"
        try:
            await tg_answer_callback(cbid, "失败")
        except Exception as e2:
            biz.detail(
                "ℹ️ [回调处理]回调应答失败：无法向 Telegram 发送回调响应。"
                "可能原因：回调已超时、Bot 权限不足、或 Telegram API 暂时不可用。"
                "影响：用户可能看不到'失败'提示,但不影响错误消息显示",
                error=type(e2).__name__,
            )
        try:
            await tg_clear_keyboard(chat_id, message_id)
        except Exception as e2:
            biz.detail(
                "ℹ️ [回调处理]清除键盘失败：无法移除 Telegram 消息的内联键盘。"
                "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                "影响：用户会看到旧的按钮界面,但不影响错误消息显示",
                chat_id=chat_id,
                message_id=message_id,
                error=type(e2).__name__,
            )
        try:
            await tg_edit_message_kb(
                chat_id,
                message_id,
                f"❌ 处理失败：{reason}（已记录日志）",
                reply_markup={"inline_keyboard": []},
            )
        except Exception as e2:
            biz.detail(
                "ℹ️ [回调处理]编辑消息失败：无法更新 Telegram 消息内容和键盘。"
                "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                "影响：尝试发送新消息显示错误信息,用户体验略有影响",
                chat_id=chat_id,
                message_id=message_id,
                error=type(e2).__name__,
            )
            try:
                await tg_send_message(chat_id, f"❌ 处理失败：{reason}（已记录日志）")
            except (RuntimeError, ValueError) as e:
                biz.detail(
                    "ℹ️ [回调处理]发送错误消息失败：无法向 Telegram 发送错误提示消息。"
                    "可能原因：聊天 ID 无效、Bot 被用户屏蔽、或 Telegram API 暂时不可用。"
                    "影响：用户无法看到错误提示,但错误已记录在日志中",
                    chat_id=chat_id,
                    error=type(e).__name__,
                )
        return


async def handle_cmd_map(chat_id: int, args: Any) -> None:
    """Show mapping from 115 share_code -> tmdb (v1.7.19 output)."""
    if isinstance(args, str):
        parts = [x for x in args.split() if x]
    else:
        try:
            parts = list(args or [])
        except (TypeError, ValueError) as e:
            biz.detail(
                "ℹ️ [命令处理]参数解析失败：无法将 /map 命令参数转换为列表。"
                "可能原因：参数类型不支持迭代、数据结构异常、或参数为 None。"
                "影响：使用空参数列表继续处理,用户会看到用法提示",
                args=str(args),
                error=type(e).__name__,
            )
            parts = []

    if not parts:
        await tg_send_message(
            chat_id,
            "用法：/map <分享链接或share_code>\n例：/map https://115.com/s/xxxxx 或 /map xxxxx",
        )
        return

    raw = " ".join([str(x) for x in parts]).strip()
    share_code, _rc = parse_share_url(raw)
    sc = (share_code or raw or "").strip()
    if not sc:
        await tg_send_message(chat_id, "❌ 未识别 share_code")
        return

    await asyncio.to_thread(init_db)
    row = await asyncio.to_thread(get_mapping, sc)
    if not row:
        await tg_send_message(chat_id, f"ℹ️ 未找到绑定：{sc}")
        return

    season = row.get("season")
    season_s = f"S{int(season):02d}" if season is not None else "-"
    await tg_send_message(
        chat_id,
        "🧷 绑定信息\n"
        f"- share_code：{row.get('share_code')}\n"
        f"- 提取码：{row.get('receive_code') or '-'}\n"
        f"- tmdb_id：{row.get('tmdb_id')}\n"
        f"- 类型：{row.get('media_type')}\n"
        f"- 标题：{row.get('title') or '-'}\n"
        f"- 年份：{row.get('year') or '-'}\n"
        f"- 季：{season_s}",
    )


async def handle_cmd_unbind(chat_id: int, args: Any) -> None:
    """Remove mapping by share_code (v1.7.19 output)."""
    if isinstance(args, str):
        parts = [x for x in args.split() if x]
    else:
        try:
            parts = list(args or [])
        except (TypeError, ValueError) as e:
            biz.detail(
                "ℹ️ [命令处理]参数解析失败：无法将 /unbind 命令参数转换为列表。"
                "可能原因：参数类型不支持迭代、数据结构异常、或参数为 None。"
                "影响：使用空参数列表继续处理,用户会看到用法提示",
                args=str(args),
                error=type(e).__name__,
            )
            parts = []
            parts = []

    if not parts:
        await tg_send_message(
            chat_id,
            "用法：/unbind <分享链接或share_code>\n例：/unbind https://115.com/s/xxxxx 或 /unbind xxxxx",
        )
        return

    raw = " ".join([str(x) for x in parts]).strip()
    share_code, _rc = parse_share_url(raw)
    sc = (share_code or raw or "").strip()
    if not sc:
        await tg_send_message(chat_id, "❌ 未识别 share_code")
        return

    await asyncio.to_thread(init_db)
    # Root-fix: unbind must purge all related learned caches; otherwise the next share
    # can still be mis-recognized via title/series caches even after share_map removal.
    row = await asyncio.to_thread(get_mapping, sc)
    ok = await asyncio.to_thread(delete_mapping, sc)
    if ok:
        purged = []
        try:
            tid = int((row or {}).get("tmdb_id")) if isinstance(row, dict) and row.get("tmdb_id") is not None else None
        except (ValueError, TypeError) as e:
            biz.detail(
                "ℹ️ [命令处理]TMDB ID 解析失败：无法从绑定记录中提取 TMDB ID。"
                "可能原因：记录数据结构异常、TMDB ID 格式错误、或数据类型转换失败。"
                "影响：无法清理相关的学习缓存,但绑定记录已删除",
                row=str(row),
                error=type(e).__name__,
            )
            tid = None
        if tid is not None:
            try:
                from tg_bot.storage import delete_series_mappings_by_tmdb_id, delete_title_mappings_by_tmdb_id

                n1 = await asyncio.to_thread(delete_title_mappings_by_tmdb_id, int(tid))
                n2 = await asyncio.to_thread(delete_series_mappings_by_tmdb_id, int(tid))
                if int(n1 or 0) > 0:
                    purged.append(f"title_cache:{int(n1)}")
                if int(n2 or 0) > 0:
                    purged.append(f"series_cache:{int(n2)}")
            except Exception:
                biz.detail(
                    "ℹ️ [命令处理]清理学习缓存失败：无法删除标题和剧集映射缓存。"
                    "可能原因：数据库连接异常、删除操作失败、或模块导入错误。"
                    "影响：旧的学习缓存可能仍然存在,下次遇到相同标题时可能误识别",
                    exc_info=True,
                )
            try:
                # Purge forward runtime cache too (avoid stale '已存在' loops).
                from forward_bridge.subscriptions import SUB_CACHE

                SUB_CACHE.pop(int(tid), None)
            except Exception as e:
                biz.detail(
                    "ℹ️ [命令处理]清理订阅缓存失败：无法从运行时缓存中移除订阅信息。"
                    "可能原因：模块导入失败、缓存键不存在、或数据类型转换错误。"
                    "影响：订阅缓存可能包含过期数据,但不影响解绑操作本身",
                    tid=tid,
                    error=type(e).__name__,
                )

        extra = f"（已清理：{', '.join(purged)}）" if purged else ""
        await tg_send_message(chat_id, f"✅ 已解除绑定：{sc}{extra}")
    else:
        await tg_send_message(chat_id, f"ℹ️ 未找到绑定：{sc}")
