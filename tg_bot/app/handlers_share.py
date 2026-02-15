from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger
from ports.tg_bot_api import tg_send_message, tg_send_message_ret
from settings.urls import get_115_share_url

from ..features import share as sh
from .pending_share_pwd import _pending_clear_async, _pending_pop_if_valid_async, _pending_set_async

biz = get_biz_logger(__name__)


async def handle_share_need_tmdb(chat_id: int) -> None:
    await tg_send_message(
        chat_id,
        "用法：/bind <tmdb_id> <115分享链接>\n"
        "示例：/bind 12345 https://115.com/s/xxxx?password=yyyy\n"
        "也可以直接发送分享链接，并在文字里附带 tmdb:12345（或文件名里含 tmdb:12345）。",
    )


async def prepare_pending_password_assist(
    *,
    chat_id: int,
    user_id: int,
    share_urls: List[str],
    hint_text: Optional[str],
    season: Optional[int],
) -> None:
    """If we see exactly one share url missing password, remember it for follow-up code message."""
    try:
        from integrations.share115 import parse_share_url as _psu
        from integrations.share115 import pick_share_host_from_url as _phu

        missing_scs: list[tuple[str, str]] = []  # (share_code, host)
        all_have_pwd = True
        for _u in share_urls or []:
            sc0, rc0 = _psu(str(_u or ""))
            if sc0 and (not str(rc0 or "").strip()):
                missing_scs.append((str(sc0), _phu(str(_u or ""))))
                all_have_pwd = False
        if len(missing_scs) == 1:
            await _pending_set_async(
                chat_id,
                user_id,
                share_code=missing_scs[0][0],
                share_host=missing_scs[0][1],
                hint_text=(hint_text if isinstance(hint_text, str) else None),
                season=(season if isinstance(season, int) else None),
            )
        elif share_urls and all_have_pwd:
            await _pending_clear_async(chat_id, user_id)
        elif share_urls and (len(missing_scs) > 1):
            await _pending_clear_async(chat_id, user_id)
    except Exception:
        # best-effort only
        biz.detail(
            "ℹ️ [分享处理]准备待处理密码辅助失败：无法保存缺少提取码的分享链接信息。"
            "可能原因：share_code 解析失败、数据结构异常、或缓存写入失败。"
            "影响：用户后续发送提取码时无法自动关联到分享链接,需要重新发送完整链接",
            exc_info=True,
        )
        return


async def handle_plain_text_pending_password(*, chat_id: int, user_id: int, text: str) -> None:
    """Handle follow-up password text after a share link without password."""
    txt0 = str(text or "")
    if not txt0.strip():
        return

    # Normalize: remove zero-width chars and convert full-width alnum to ASCII.
    try:
        for ch in ("\u200b", "\u200c", "\u200d", "\ufeff"):
            txt0 = txt0.replace(ch, "")
    except Exception:
        biz.detail(
            "ℹ️ [分享处理]移除零宽字符失败：无法清理文本中的不可见字符。"
            "可能原因：文本编码异常、字符串操作失败、或文本包含特殊 Unicode 序列。"
            "影响：提取码识别可能受到零宽字符干扰,导致匹配失败",
            exc_info=True,
        )
        pass

    try:
        fw = {}
        for i in range(10):
            fw[ord(chr(0xFF10 + i))] = ord(str(i))
        for i in range(26):
            fw[ord(chr(0xFF21 + i))] = ord(chr(ord("A") + i))
        for i in range(26):
            fw[ord(chr(0xFF41 + i))] = ord(chr(ord("a") + i))
        txt = txt0.translate(fw).strip()
    except Exception:
        biz.detail(
            "ℹ️ [分享处理]全角转半角失败：无法将全角字符转换为半角 ASCII 字符。"
            "可能原因：字符映射表构建失败、translate 方法异常、或文本编码问题。"
            "影响：全角提取码无法被正确识别,用户需要使用半角字符重新发送",
            exc_info=True,
        )
        txt = txt0.strip()

    code = ""
    m = re.search(r"(?i)(?:提取码|提取碼|取码|密码|password|pwd|code)\s*[:：=\-]?\s*([0-9A-Za-z]{3,16})(?![0-9A-Za-z])", txt)
    if m:
        code = str(m.group(1) or "").strip()
    else:
        cand = txt.strip(" \t\r\n￥$#[](){}<>《》【】（）\"'“”‘’.,;:!?，。！？、：；")
        if re.fullmatch(r"[0-9A-Za-z]{3,16}", cand):
            code = cand
    if not code:
        return

    rec = await _pending_pop_if_valid_async(chat_id, user_id)
    if not rec:
        return
    sc = str(rec.get("share_code") or "").strip()
    if not sc:
        return

    try:
        from integrations.share115 import build_share_url

        share_url = build_share_url(sc, code, rec.get("share_host") or None)
    except Exception:
        biz.detail(
            "ℹ️ [分享处理]构建分享 URL 失败：无法组装带提取码的完整分享链接。"
            "可能原因：share_code 格式异常、提取码包含非法字符、或 URL 构建函数逻辑错误。"
            "影响：使用备用方法构建 URL,可能缺少某些参数",
            exc_info=True,
        )
        share_url = get_115_share_url(sc, code)

    await _pending_clear_async(chat_id, user_id)

    try:
        await sh.handle_share_without_tmdb(
            chat_id=chat_id,
            user_id=user_id,
            share_url=share_url,
            hint_text=(rec.get("hint_text") or None),
            season_hint=(int(rec.get("season")) if str(rec.get("season") or "").isdigit() else None),
        )
    except Exception:
        biz.detail(
            "ℹ️ [分享处理]待处理密码流程失败：无法使用提取码自动处理分享链接。"
            "可能原因：分享链接解析失败、TMDB 搜索异常、或订阅创建失败。"
            "影响：用户需要重新发送完整的分享链接(包含提取码)",
            exc_info=True,
        )
        await tg_send_message(chat_id, "⚠️ 已收到提取码，但处理失败：请把完整分享链接（带提取码）重新发一次")


async def run_share_urls(
    *,
    chat_id: int,
    user_id: int,
    share_urls: List[str],
    tmdb_id: Optional[int],
    season: Optional[int],
    hint_text: Optional[str],
) -> None:
    """Run share flow for multiple share links."""
    for share_url in share_urls or []:
        share_url = str(share_url or "").strip()
        if not share_url:
            continue
        try:
            if tmdb_id:
                season_i: Optional[int] = None
                if season is not None:
                    try:
                        season_i = int(season)
                    except Exception:
                        biz.detail(
                            "ℹ️ [分享处理]解析季数失败：无法将季数参数转换为整数。"
                            "可能原因：季数格式异常、包含非数字字符、或数值超出范围。"
                            "影响：季数信息丢失,订阅可能无法正确关联到特定季度",
                            exc_info=True,
                        )
                        season_i = None

                reply_raw = await sh.handle_share_link(
                    chat_id,
                    int(tmdb_id),
                    share_url,
                    season=season_i,
                    media_type=("tv" if season_i is not None else None),
                )
                await tg_send_message_ret(chat_id, reply_raw.text, reply_markup=reply_raw.reply_markup)
                continue

            await sh.handle_share_without_tmdb(
                chat_id=chat_id,
                user_id=user_id,
                share_url=share_url,
                hint_text=hint_text,
                season_hint=(int(season) if season is not None else None),
            )
        except Exception as e:
            biz.fail("❌ 分享处理流程崩溃", exc_info=True)
            try:
                reason = str(e).strip() or type(e).__name__
            except Exception:
                biz.detail(
                    "ℹ️ [分享处理]获取异常原因失败：无法提取异常对象的字符串表示。"
                    "可能原因：异常对象的 __str__ 方法本身抛出异常、或异常对象包含不可序列化的数据。"
                    "影响：用户会看到异常类型名而非详细错误信息,但不影响错误处理流程",
                    exc_info=True,
                )
                reason = type(e).__name__
            if len(reason) > 160:
                reason = reason[:158] + "…"
            await tg_send_message_ret(chat_id, f"❌ 分享处理失败：{reason}（已记录日志）")
            continue


async def handle_share(*, chat_id: int, user_id: int, chat_type: str, parsed: Dict[str, Any]) -> None:
    share_url = str(parsed.get("share_url") or "").strip()
    tmdb_id = parsed.get("tmdb_id")
    season = parsed.get("season")

    if tmdb_id:
        try:
            tmdb_id_i = int(tmdb_id)
        except Exception:
            biz.detail(
                "ℹ️ [分享处理]解析 TMDB ID 失败：无法将 TMDB ID 参数转换为整数。"
                "可能原因：TMDB ID 格式异常、包含非数字字符、或数值超出范围。"
                "影响：无法创建订阅,用户会看到'TMDB id 无效'错误提示",
                exc_info=True,
            )
            tmdb_id_i = 0
        if tmdb_id_i <= 0:
            await tg_send_message(chat_id, "❌ TMDB id 无效")
            return

        season_i: Optional[int] = None
        if season is not None:
            try:
                season_i = int(season)
            except Exception:
                biz.detail("⚠️ 解析季数失败", exc_info=True)
                season_i = None

        reply_raw = await sh.handle_share_link(
            chat_id,
            tmdb_id_i,
            share_url,
            season=season_i,
            media_type=("tv" if season_i is not None else None),
        )
        await tg_send_message_ret(chat_id, reply_raw.text, reply_markup=reply_raw.reply_markup)
        return

    await sh.handle_share_without_tmdb(
        chat_id=chat_id,
        user_id=user_id,
        share_url=share_url,
        hint_text=parsed.get("hint_text"),
        season_hint=(int(season) if season is not None and str(season).isdigit() else None),
    )
