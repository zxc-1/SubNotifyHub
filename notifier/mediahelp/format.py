from __future__ import annotations

import json
from datetime import datetime
from core.logging import get_biz_logger
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from notifier.models import NotificationContent

from .anti_loop import break_forward_triggers
from .models import MediaHelpNotifyPayload

biz = get_biz_logger(__name__)


def _format_ts(ts: Optional[datetime] | Optional[str]) -> str:
    """Format timestamp for user-facing notifications (local time, seconds)."""
    if not ts:
        return ""
    try:
        if isinstance(ts, datetime):
            dtv = ts
        else:
            s = str(ts).strip()
            # Support common ISO forms
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            dtv = datetime.fromisoformat(s)
        # Convert aware UTC to local time for display
        if dtv.tzinfo is not None:
            dtv = dtv.astimezone()
        return dtv.strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        biz.detail(
            "ℹ️ [时间戳格式化]失败：无法将时间戳转换为标准格式。"
            "可能原因：时间戳格式不标准、时区信息缺失、或类型转换失败。"
            "影响：将使用降级格式显示时间，可能不够精确",
            raw=repr(ts)
        )
        # Fallback: keep only up to seconds
        s2 = str(ts)
        if len(s2) >= 19:
            return s2[:19].replace("T", " ")
        return s2

def _append_ts(lines: List[str], ts: Optional[datetime] | Optional[str]) -> None:
    """Append a single time line at the end."""
    ts_str = _format_ts(ts)
    if not ts_str:
        return
    lines.append(f"🕒 时间：{ts_str}")


def _truncate_source_value_b(raw: str, *, max_len: int = 50) -> str:
    """Truncate a long 'source' string for share-link notifications.

    Strategy B (per request): keep only "domain + leading path" and cut to
    max_len, appending an ellipsis.

    Examples:
      - https://example.com/a/b/c/d -> example.com/a/b/c/d
      - example.com/a/b/c/d        -> example.com/a/b/c/d
      - plain text very long       -> plain text very lo…
    """
    s = (raw or "").strip()
    if not s:
        return ""

    # Extract URL if the string contains one (e.g. "xxx分享/https://..." )
    m = re.search(r"(https?://\S+)", s)
    url = m.group(1) if m else ""

    display = ""
    if url:
        try:
            u = urlparse(url)
            host = (u.netloc or "").strip()
            path = (u.path or "").strip()
            # Remove trailing slash for a cleaner look
            if path.endswith("/") and len(path) > 1:
                path = path[:-1]
            display = f"{host}{path}" if host else url
        except ValueError:
            biz.detail(
                "ℹ️ [URL 解析]失败：无法解析分享链接中的 URL 结构。"
                "可能原因：URL 格式不规范、包含特殊字符、或协议不支持。"
                "影响：将使用原始 URL 显示，可能较长",
                raw=url[:100]
            )
            display = url
    else:
        # Try parsing as domain/path without scheme
        try:
            u = urlparse("https://" + s)
            host = (u.netloc or "").strip()
            path = (u.path or "").strip()
            if host and "." in host:
                if path.endswith("/") and len(path) > 1:
                    path = path[:-1]
                display = f"{host}{path}" if path else host
        except ValueError:
            biz.detail(
                "ℹ️ [域名路径解析]失败：无法解析纯文本中的域名和路径。"
                "可能原因：文本不是有效的域名格式、或包含特殊字符。"
                "影响：将使用原始文本显示",
                raw=s[:100]
            )
            display = ""

    if not display:
        display = s

    if max_len > 3 and len(display) > max_len:
        return display[: max_len - 1] + "…"
    return display
def _derive_media_key(event: str, data: Dict[str, Any]) -> str:
    """Derive a stable media_key for dedup.

    Why:
      - The notifier worker has a second-layer dedup. When media_key is missing,
        it falls back to hashing the content signature, which can be too
        aggressive for fixed-header notifications (e.g. "📌 新建订阅任务(...)"
        repeated quickly).
      - By attaching a stable media_key (tmdb + season scope), we dedup only
        truly identical events for the *same* media.
    """
    try:
        tmdb_id = data.get("tmdb_id")
        if tmdb_id is None:
            tmdb_id = data.get("tmdbid")
        if tmdb_id is None:
            return ""
        tid = int(tmdb_id)
        if tid <= 0:
            return ""

        # Season scope (TV)
        season = data.get("season")
        selected = data.get("selected_seasons") or []
        suffix = ""
        if season is not None:
            try:
                suffix = f":s{int(season)}"
            except (ValueError, TypeError):
                biz.detail(
                    "ℹ️ [季度编号转换]失败：无法将 season 参数转换为整数。"
                    "可能原因：传入了非数字字符串、None 值、或其他无效类型。"
                    "影响：媒体去重键中季度信息将显示为 '?'",
                    raw=repr(season)
                )
                suffix = ":s?"
        elif selected:
            try:
                ss = sorted({int(x) for x in list(selected) if str(x).strip()})
                if ss:
                    suffix = ":seasons:" + ",".join(str(x) for x in ss)
            except (ValueError, TypeError):
                biz.detail(
                    "ℹ️ [选定季度列表转换]失败：无法将 selected_seasons 转换为整数列表。"
                    "可能原因：列表包含非数字元素、格式异常、或类型转换失败。"
                    "影响：媒体去重键中将只标记为 'seasons' 而不显示具体季度",
                    raw=repr(selected)
                )
                suffix = ":seasons"

        # Keep it short + stable.
        return f"tmdb:{tid}{suffix}"
    except (ValueError, TypeError):
        biz.detail(
            "ℹ️ [媒体去重键生成]失败：无法生成稳定的媒体去重标识。"
            "可能原因：TMDB ID 缺失或无效、季度信息格式异常、或类型转换失败。"
            "影响：通知去重将使用内容哈希，可能导致相同媒体的不同通知被误判为重复",
            tmdb_id=repr(data.get('tmdb_id')), season=repr(data.get('season'))
        )
        return ""


def _normalize_source_ctx(d: Dict[str, Any]) -> tuple[str, str, str, str, str]:
    """Normalize source display for subscription notifications.

    Returns: (icon, display_name, kind, source_label, source_value)
      - kind in {"hotlist", "share", "forward", "webui"}
    """
    source_tag_raw = (d.get("source_tag") or "").strip() or "Forward 客户端"
    source_label = (d.get("source_label") or "").strip()
    source_value = (d.get("source_value") or "").strip()

    st = source_tag_raw
    st_norm = re.sub(r"\s+", "", st)

    # Web UI (TG Bot page)
    if ("WebUI" in st_norm) or ("TGBot页面" in st_norm) or ("TGbot页面" in st_norm) or ("TG" in st_norm and "页面" in st_norm and "UI" in st_norm):
        return "🌐", "Web UI（TG Bot 页面）", "webui", source_label, source_value
    # Hotlist / 榜单来源：历史上 source_tag 既可能是“热榜订阅”，也可能是“榜单订阅/榜单…”。
    # 为了保证“榜单行置顶 + 去掉（包含当前）”这一展示规则不因 tag 命名变化而失效，
    # 这里用更稳健的判定。
    if ("热榜" in st) or ("榜单" in st) or (("豆瓣" in st) and ("榜" in st)):
        return "🔥", "热榜订阅", "hotlist", source_label, source_value
    if "分享链接" in st or "链接" in st:
        return "🔗", "分享链接", "share", source_label, source_value
    # Default: Forward client / other sources
    return "🛰️", "Forward 客户端", "forward", source_label, source_value


def _build_sys_header(d: Dict[str, Any], title_line: str) -> List[str]:
    """Build unified header for system/login notifications.

    Layout:
      <icon> 来源：...
      <title_line>
      ────────────

    For hotlist operations, also shows the list name (if present) as an extra line.
    """
    src_icon, src_disp, _src_kind, source_label, source_value = _normalize_source_ctx(d)

    def _strip_include_current(v: str) -> str:
        vv = (v or "").strip()
        if not vv:
            return vv
        try:
            vv = re.sub(r"[（(]包含当前[）)]\s*$", "", vv).strip()
        except ValueError:
            biz.detail("正则替换失败（已忽略）", raw=v[:50])
        return vv

    label_norm = (source_label or "").strip()
    if label_norm == "榜单" and source_value:
        v2 = _strip_include_current(source_value)
        return [
            f"{src_icon} 来源：{src_disp}",
            f"📋 榜单：{v2}",
            title_line,
            "────────────",
        ]

    return [
        f"{src_icon} 来源：{src_disp}",
        title_line,
        "────────────",
    ]


def _build_op_header(d: Dict[str, Any], op_title: str) -> tuple[List[str], bool]:
    """Build the common 3-line header + optional context line."""
    src_icon, src_disp, src_kind, source_label, source_value = _normalize_source_ctx(d)
    def _strip_include_current(v: str) -> str:
        vv = (v or "").strip()
        if not vv:
            return vv
        try:
            vv = re.sub(r"[（(]包含当前[）)]\s*$", "", vv).strip()
        except ValueError:
            biz.detail("正则替换失败（已忽略）", raw=v[:50])
        return vv

    label_norm = (source_label or "").strip()

    # List context: make the 榜单 context super prominent and put it ABOVE the op title.
    # NOTE: do not rely solely on src_kind == hotlist, because upstream source_tag naming
    # may drift (e.g. "榜单订阅"), while source_label/value is stable.
    if label_norm == "榜单" and source_value:
        v2 = _strip_include_current(source_value)
        lines = [
            f"{src_icon} 来源：{src_disp}",
            f"📋 榜单：{v2}",
            f"📌 {op_title}",
            "────────────",
        ]
        return lines, True

    lines = [
        f"{src_icon} 来源：{src_disp}",
        f"📌 {op_title}",
        "────────────",
    ]
    has_ctx = False
    # For share-link originated operations, users only care about the actual media
    # (title/tmdb/season) and the unified header. The legacy "来源：xxx" line was
    # confusing and also easily mis-detected by downstream parsers. We therefore
    # DROP the extra context line entirely for share-link operations.
    if src_kind != "share" and source_label and source_value:
        v = source_value
        # Even in legacy layouts, ensure hotlist suffix does not leak.
        if label_norm == "榜单":
            v = _strip_include_current(v)
        lines.append(f"{source_label}：{v}")
        has_ctx = True
    return lines, has_ctx


def _format_season_text(season: Any, selected_seasons: Any) -> str:
    """Format a season-range text. Empty means '全季'."""
    sel = selected_seasons or []
    if sel:
        try:
            seasons_int = sorted({int(s) for s in sel})
            if len(seasons_int) == 1:
                return f"第 {seasons_int[0]} 季"
            joined = "、".join(str(s) for s in seasons_int)
            return f"第 {joined} 季"
        except (ValueError, TypeError):
            biz.detail(
                "ℹ️ [选定季度列表转换]失败：无法将 selected_seasons 转换为整数列表。"
                "可能原因：列表包含非数字元素、格式异常、或类型转换失败。"
                "影响：季度信息将显示为'全季'而不是具体季度",
                raw=repr(sel)
            )
            return "全季"
    if season is not None:
        try:
            return f"第 {int(season)} 季"
        except (ValueError, TypeError):
            biz.detail(
                "ℹ️ [季度编号转换]失败：无法将 season 参数转换为整数。"
                "可能原因：传入了非数字字符串、None 值、或其他无效类型。"
                "影响：将使用原始值显示季度信息",
                raw=repr(season)
            )
            return f"第 {season} 季"
    return "全季"
def _hint_for_detail(detail: str) -> str:
    """
    根据 detail 文本，给出一段中文提示。
    """
    text = detail or ""
    lower = text.lower()

    # 登录相关
    if "not authenticated" in lower or "未登录" in text or "token" in lower:
        return "MediaHelp 未登录或 token 已过期，请在 Forward 中重新登录。"

    # 已存在订阅
    if "已存在相同配置的订阅任务" in text or "订阅已存在" in text:
        return "该影片已经存在相同配置的订阅任务，本次未重复创建。"

    # 超时 / 网络
    if "timeout" in lower or "timed out" in lower:
        return "请求 MediaHelp 超时，请检查网络连接或稍后再试。"

    # 404 之类
    if "404" in text and ("Not Found" in text or "未找到" in text):
        return "MediaHelp 接口返回 404，请检查 MediaHelp 地址和版本是否正确。"

    # 默认兜底
    return "请打开 MediaHelp 面板查看详细错误信息，并检查 Forward 与 MediaHelp 的配置是否正确。"


def _append_reason_and_hint(lines: List[str], detail: str) -> None:
    """
    按统一格式追加：
      📄 原因：...
      ℹ️ 说明：...
    """
    lines.append(f"📄 原因：{detail}")
    hint = _hint_for_detail(detail)
    if hint:
        lines.append(f"ℹ️ 说明：{hint}")

def build_mediahelp_notification(payload: MediaHelpNotifyPayload) -> Optional[NotificationContent]:
    """
    把 MediaHelp/Forward 传来的 payload，转成 NotificationContent。
    文案逻辑完全按照你现在 main.py 里的写法。
    """
    event = (payload.event or "").strip()
    d = payload.data or {}
    ts = payload.ts

    # 更新订阅后，Forward 可能会自动触发一次“手动执行订阅成功”事件；该事件不需要通知
    if event == "mediahelp_sub_execute_ok":
        return None

    lines: List[str] = []
    tags: List[str] = ["mediahelp"]

    # 1️⃣ 调试事件
    if event == "mediahelp_debug":
        first_line = "🔧 MediaHelp 调试通知 -- Forward客户端"
        lines = [
            first_line,
            "",
            "这是一条从 MediaHelp 转发过来的调试消息，用于验证通知链路是否正常。",
        ]
        if d:
            try:
                lines.append("📄 附加数据：")
                lines.append(json.dumps(d, ensure_ascii=False, indent=2))
            except (TypeError, ValueError):
                biz.detail(
                    "ℹ️ [JSON 序列化]失败：无法将附加数据序列化为 JSON 格式。"
                    "可能原因：数据包含不可序列化的对象、循环引用、或特殊类型。"
                    "影响：将使用字符串表示显示数据，格式可能不够美观",
                    data_type=type(d).__name__
                )
                lines.append(f"📄 附加数据：{d}")
        _append_ts(lines, ts)
        tags.append("debug")

    # 2️⃣ 登录成功
    elif event == "mediahelp_login_success":
        username = d.get("username") or ""
        lines = _build_sys_header(d, "✅ MediaHelp 登录成功")
        if username:
            lines.append(f"👤 用户名：{username}")

        via = str(d.get("login_via") or "").strip().lower()
        if via == "webui":
            lines.append("🔐 登录位置：🌐 Web UI · TG Bot 页面")
            lines.append("📄 说明：已在 Web UI 的 TG Bot 页面完成登录，后续订阅操作将使用此会话。")
        else:
            lines.append("🔐 登录位置：🛰️ Forward 客户端")
            lines.append("📄 说明：已在 Forward 客户端完成登录，后续订阅操作将使用此会话。")

        _append_ts(lines, ts)
        tags.append("login")

    # 3️⃣ 登录失败
    elif event == "mediahelp_login_failed":
        username = d.get("username") or ""
        status_code = d.get("status_code")
        reason = d.get("reason") or ""
        lines = _build_sys_header(d, "❌ MediaHelp 登录失败")
        if username:
            lines.append(f"👤 用户名：{username}")
        if status_code is not None and str(status_code).strip() != "":
            lines.append(f"📡 HTTP 状态码：{status_code}")
        if reason:
            lines.append(f"📄 原因：{reason}")
        else:
            lines.append("📄 原因：MediaHelp 登录失败。")
        lines.append("📄 说明：登录失败，请手动登录后重试。")
        lines.append("👉 登录入口：🛰️ Forward 客户端 / 🌐 Web UI · TG Bot 页面")
        _append_ts(lines, ts)
        tags.append("login_failed")

    # 3️⃣.1️⃣ 未认证 / 会话失效（HTTP 401）
    elif event == "mediahelp_not_authenticated":
        detail = d.get("detail") or d.get("reason") or "HTTP 401 / Not authenticated"
        lines = _build_sys_header(d, "⚠️ MediaHelp 未登录或会话已失效")
        lines.append(f"📄 原因：{detail}")
        lines.append("📄 说明：检测到会话失效，将尝试自动重新登录并重试本次请求。")
        lines.append("👉 可手动登录入口：🛰️ Forward 客户端 / 🌐 Web UI · TG Bot 页面")
        _append_ts(lines, ts)
        tags.append("login_required")

    # 4️⃣ 新建订阅任务成功
    elif event == "mediahelp_sub_created":
        title = d.get("title") or "未知标题"
        tmdb_id = d.get("tmdb_id")
        season = d.get("season")
        selected_seasons = d.get("selected_seasons") or []
        media_type = (d.get("media_type") or "").lower()

        yv = d.get("year")
        year = (str(yv).strip() if yv is not None else "")

        # Title display: append year when provided and not already present
        title_disp = title
        if year and year.isdigit() and len(year) == 4 and (year not in title):
            title_disp = f"{title}（{year}）"

        # TV 判断：media_type=tv 或有季信息/selected_seasons
        is_tv = media_type == "tv" or season is not None or bool(selected_seasons)

        # Header (unified; strips hotlist '（包含当前）' etc.)
        lines, has_ctx = _build_op_header(d, "新建订阅任务")

        if is_tv:
            # 订阅范围：第几季/全季
            season_text = ""
            if selected_seasons:
                try:
                    seasons_int = sorted({int(s) for s in selected_seasons})
                    if len(seasons_int) == 1:
                        season_text = f"第 {seasons_int[0]} 季"
                    else:
                        joined = "、".join(str(s) for s in seasons_int)
                        season_text = f"第 {joined} 季"
                except (ValueError, TypeError):
                    biz.detail(
                        "ℹ️ [选定季度列表转换]失败：无法将 selected_seasons 转换为整数列表。"
                        "可能原因：列表包含非数字元素、格式异常、或类型转换失败。"
                        "影响：季度信息将显示为'全季'而不是具体季度",
                        raw=repr(selected_seasons)
                    )
                    season_text = "全季"
            elif season is not None:
                season_text = f"第 {season} 季"
            else:
                season_text = "全季"

            if has_ctx:
                lines.append("")
            lines.append(f"📺 剧集：{title_disp}")
            if season_text:
                lines.append(f"📺 订阅范围：{season_text}")
            tags.append("sub_created_tv")
        else:
            if has_ctx:
                lines.append("")
            lines.append(f"🎬 电影：{title_disp}")
            tags.append("sub_created_movie")

        if tmdb_id is not None:
            lines.append(f"🆔 TMDB：{tmdb_id}")

        lines.append("📄 说明：已在 MediaHelp 中创建新的订阅任务。")
        _append_ts(lines, ts)

    # 5️⃣ 更新订阅季（追加/修改季）
    elif event == "mediahelp_sub_updated_seasons":
        title = d.get("title") or "未知标题"
        tmdb_id = d.get("tmdb_id")
        selected_seasons = d.get("selected_seasons") or []

        yv = d.get("year")
        year = (str(yv).strip() if yv is not None else "")
        title_disp = title
        if year and year.isdigit() and len(year) == 4 and (year not in title):
            title_disp = f"{title}（{year}）"

        lines, has_ctx = _build_op_header(d, "已更新订阅任务")

        if has_ctx:
            lines.append("")
        lines.append(f"📺 剧集：{title_disp}")
        season_text = _format_season_text(None, selected_seasons)
        lines.append(f"📺 已更新订阅季：{season_text}")

        if tmdb_id is not None:
            lines.append(f"🆔 TMDB：{tmdb_id}")

        lines.append("📄 说明：已成功更新该剧的订阅季配置。")
        _append_ts(lines, ts)
        tags.append("sub_updated")

# 6️⃣ 删除订阅
    elif event == "mediahelp_sub_deleted":
        tmdb_id = d.get("tmdb_id")
        title = d.get("title") or f"TMDB {tmdb_id}"
        media_type = (d.get("media_type") or "movie").lower()
        season = d.get("season")
        selected_seasons = d.get("selected_seasons") or []

        title = str(title).replace("[订阅]", "").strip()
        is_tv = media_type == "tv" or season is not None or bool(selected_seasons)

        yv = d.get("year")
        year = (str(yv).strip() if yv is not None else "")
        title_disp = title
        if year and year.isdigit() and len(year) == 4 and (year not in title):
            title_disp = f"{title}（{year}）"

        lines, has_ctx = _build_op_header(d, "已删除订阅任务")

        if has_ctx:
            lines.append("")

        if is_tv:
            lines.append(f"📺 剧集：{title_disp}")
            season_text = _format_season_text(season, selected_seasons)
            lines.append(f"📺 已删除订阅范围：{season_text}")
        else:
            lines.append(f"🎬 电影：{title_disp}")

        if tmdb_id is not None:
            lines.append(f"🆔 TMDB：{tmdb_id}")

        lines.append("📄 说明：该订阅任务已从 MediaHelp 中删除。")
        _append_ts(lines, ts)
        tags.append("sub_deleted")

# 7️⃣ 未找到订阅（当作已经删掉）
    elif event == "mediahelp_sub_not_found":
        tmdb_id = d.get("tmdb_id")
        title = d.get("title") or ""

        yv = d.get("year")
        year = (str(yv).strip() if yv is not None else "")
        title_disp = title
        if year and year.isdigit() and len(year) == 4 and title and (year not in title):
            title_disp = f"{title}（{year}）"

        lines, has_ctx = _build_op_header(d, "订阅任务未找到")

        if has_ctx:
            lines.append("")

        if title_disp:
            lines.append(f"📌 标题：{title_disp}")

        if tmdb_id is not None:
            lines.append(f"🆔 TMDB：{tmdb_id}")

        lines.append("📄 说明：MediaHelp 中未找到对应订阅，视为已经删除，无需再次操作。")
        _append_ts(lines, ts)
        tags.append("sub_not_found")

# 8️⃣ 已存在订阅（不重复创建）
    elif event == "mediahelp_sub_already":
        title = d.get("title") or "未知标题"
        tmdb_id = d.get("tmdb_id")
        season = d.get("season")
        reason = d.get("reason") or ""

        media_type = str(d.get("media_type") or "").lower().strip()

        # 判断是否是剧集：优先看 media_type，其次看 season / reason
        is_tv = media_type == "tv" or season is not None or reason in (
            "all_seasons",
            "season_already_in_list",
            "create_api_return_exists",
        )

        yv = d.get("year")
        year = (str(yv).strip() if yv is not None else "")
        title_disp = title
        if year and year.isdigit() and len(year) == 4 and (year not in title):
            title_disp = f"{title}（{year}）"

        lines, has_ctx = _build_op_header(d, "订阅任务已存在")

        if has_ctx:
            lines.append("")

        if is_tv:
            lines.append(f"📺 剧集：{title_disp}")
            if season is not None:
                lines.append(f"📺 本次订阅季：第 {season} 季")
        else:
            lines.append(f"🎬 电影：{title_disp}")

        if tmdb_id is not None:
            lines.append(f"🆔 TMDB：{tmdb_id}")

        # 不同 reason 的中文说明（保持原逻辑）
        if reason == "all_seasons":
            lines.append("📄 说明：该剧已设置为全季订阅，所有季都视为已订阅。")
        elif reason == "season_already_in_list":
            lines.append("📄 说明：当前季已经在订阅季列表中，无需重复添加。")
        elif reason == "not_season_mode_or_not_tv":
            lines.append("📄 说明：当前为非按季 / 电影模式，只要存在订阅任务就视为已订阅。")
        elif reason == "create_api_return_exists":
            lines.append("📄 说明：MediaHelp 返回“订阅已存在”，未重复创建。")
        else:
            lines.append("📄 说明：订阅已存在，本次未重复创建。")

        _append_ts(lines, ts)
        tags.append("sub_already")

# 9️⃣ 创建订阅失败
    elif event == "mediahelp_sub_create_failed":
        title = d.get("title") or "未知标题"
        tmdb_id = d.get("tmdb_id")
        media_type = (d.get("media_type") or "").lower()
        season = d.get("season")
        selected_seasons = d.get("selected_seasons") or []
        detail = d.get("detail") or "创建订阅任务时出现未知错误。"

        # 全季订阅时 season 可能为 None（selected_seasons=[]），因此不能只靠 season 判断
        is_tv = (media_type == "tv") or (season is not None) or (len(selected_seasons) > 0)

        yv = d.get("year")
        year = (str(yv).strip() if yv is not None else "")
        title_disp = title
        if year and year.isdigit() and len(year) == 4 and (year not in title):
            title_disp = f"{title}（{year}）"

        lines, has_ctx = _build_op_header(d, "创建订阅失败")

        if has_ctx:
            lines.append("")

        if is_tv:
            lines.append(f"📺 剧集：{title_disp}")
            # 写清楚第几季（如果有）
            if season is not None:
                lines.append(f"📺 本次订阅季：第 {season} 季")
            else:
                season_text = _format_season_text(None, selected_seasons)
                lines.append(f"📺 本次订阅范围：{season_text}")
        else:
            lines.append(f"🎬 电影：{title_disp}")

        if tmdb_id is not None:
            lines.append(f"🆔 TMDB：{tmdb_id}")

        _append_reason_and_hint(lines, detail)
        _append_ts(lines, ts)
        tags.append("sub_create_failed")

# 🔟 更新订阅季失败
    elif event == "mediahelp_sub_update_failed":
        title = d.get("title") or "未知标题"
        tmdb_id = d.get("tmdb_id")
        selected_seasons = d.get("selected_seasons") or []
        detail = d.get("detail") or "更新订阅季时出现未知错误。"

        yv = d.get("year")
        year = (str(yv).strip() if yv is not None else "")
        title_disp = title
        if year and year.isdigit() and len(year) == 4 and (year not in title):
            title_disp = f"{title}（{year}）"

        lines, has_ctx = _build_op_header(d, "更新订阅失败")

        if has_ctx:
            lines.append("")

        lines.append(f"📺 剧集：{title_disp}")
        if selected_seasons:
            season_text = _format_season_text(None, selected_seasons)
            lines.append(f"📺 目标订阅季：{season_text}")

        if tmdb_id is not None:
            lines.append(f"🆔 TMDB：{tmdb_id}")

        _append_reason_and_hint(lines, detail)
        _append_ts(lines, ts)
        tags.append("sub_update_failed")

# 1️⃣1️⃣ 删除订阅失败
    elif event == "mediahelp_sub_delete_failed":
        title = d.get("title") or "未知标题"
        tmdb_id = d.get("tmdb_id")
        media_type = (d.get("media_type") or "movie").lower()
        season = d.get("season")
        selected_seasons = d.get("selected_seasons") or []
        detail = d.get("detail") or "删除订阅任务时出现未知错误。"

        is_tv = media_type == "tv" or season is not None or bool(selected_seasons)

        yv = d.get("year")
        year = (str(yv).strip() if yv is not None else "")
        title_disp = title
        if year and year.isdigit() and len(year) == 4 and (year not in title):
            title_disp = f"{title}（{year}）"

        lines, has_ctx = _build_op_header(d, "删除订阅失败")

        if has_ctx:
            lines.append("")

        if is_tv:
            lines.append(f"📺 剧集：{title_disp}")
            season_text = _format_season_text(season, selected_seasons)
            if season_text:
                lines.append(f"📺 删除范围：{season_text}")
        else:
            lines.append(f"🎬 电影：{title_disp}")

        if tmdb_id is not None:
            lines.append(f"🆔 TMDB：{tmdb_id}")

        _append_reason_and_hint(lines, detail)
        _append_ts(lines, ts)
        tags.append("sub_delete_failed")





    # 9️⃣ 其它未知事件，做个兜底
    else:
        first_line = f"ℹ️ 收到未知 MediaHelp 事件：{event} -- Forward客户端"
        lines = [first_line, ""]
        try:
            lines.append("📄 原始数据：")
            lines.append(json.dumps(d, ensure_ascii=False, indent=2))
        except (TypeError, ValueError):
            biz.detail(
                "ℹ️ [JSON 序列化]失败：无法将原始数据序列化为 JSON 格式。"
                "可能原因：数据包含不可序列化的对象、循环引用、或特殊类型。"
                "影响：将使用字符串表示显示数据，格式可能不够美观",
                data_type=type(d).__name__
            )
            lines.append(f"📄 原始数据：{d}")
        _append_ts(lines, ts)
        tags.append("unknown")

    text = "\n".join(lines)
    # 防回流：打断触发词，避免 Forward/自动匹配把回执再吃回去。
    text = break_forward_triggers(text)
    # Attach stable fields for downstream dedup / observability.
    media_key = _derive_media_key(event, d)
    return NotificationContent(text=text, event=event, media_key=media_key)

