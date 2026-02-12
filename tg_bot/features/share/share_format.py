from __future__ import annotations

from core.logging import get_biz_logger
biz = get_biz_logger(__name__)

import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

from settings.urls import get_tmdb_detail_url

def _human_media_type(mt: str) -> Tuple[str, str]:
    """Return (icon, label) for media_type."""
    m = (mt or "").strip().lower()
    if m == "tv":
        return "📺", "剧"
    return "🎬", "电影"


def _fmt_year(year: Any) -> str:
    try:
        y = int(year)
        if 1800 <= y <= 2200:
            return str(y)
    except Exception:
        biz.detail("解析年份失败", exc_info=True)
        pass
    return ""


def _fmt_season(season: Optional[int]) -> str:
    if season is None:
        return ""
    try:
        return f"S{int(season):02d}"
    except Exception:
        biz.detail("格式化季数失败", exc_info=True)
        return ""


def _to_int(val: Any, default: int = 0) -> int:
    """安全转换为整数"""
    if val is None:
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def _render_share_receipt(
    *,
    action_line: str,
    share_url: str,
    share_code: str,
    receive_code: str,
    share_title: str,
    tmdb_id: int,
    season: Optional[int],
    media_type: str,
    sub_title: str,
    sub_year: Any,
    auto_matched: bool,
    auto_picked: Optional[Dict[str, Any]] = None,
) -> str:
    """Render the "receipt card" text for share-link binding."""
    lines: List[str] = []
    lines.append(action_line.strip())

    # Auto match (only when explicitly flagged)
    if auto_matched and isinstance(auto_picked, dict):
        t = str(auto_picked.get("title") or "").strip()
        y = _fmt_year(auto_picked.get("year"))
        mt = str(auto_picked.get("media_type") or media_type or "").strip().lower()
        _, mlabel = _human_media_type(mt)
        if t:
            lines.append(f"🤖 自动匹配：{t}{f' ({y})' if y else ''} · {mlabel}")

    # Share title (best-effort)
    pwd_badge = "｜🔑有提取码" if str(receive_code or "").strip() else ""
    st = str(share_title or "").strip()
    if not st:
        st = str(share_code or "").strip()

    # Display-only: for season-folder shares (e.g. "Season 4"), show a more informative label
    # using the matched media title and season number. This does NOT change matching or subscription logic.
    if st:
        st_display = st
        if season is not None:
            base = str(sub_title or "").strip()
            y2_share = _fmt_year(sub_year)
            try:
                season_i = int(season)
                season_code = f"S{season_i:02d}"
            except Exception:
                biz.detail("格式化季数失败", exc_info=True)
                season_code = str(season).strip()
            st_l = st.lower()
            is_generic_season = bool(
                st_l.startswith("season")
                or re.match(r"^s\d{1,2}$", st_l)
                or re.match(r"^season\s*0*\d+$", st_l)
            )
            if base:
                # Prefer: "剧名 (年份) · S04". If the folder name isn't generic, keep it as a suffix.
                prefix = f"{base}{f' ({y2_share})' if y2_share else ''} · {season_code}"
                st_display = prefix if is_generic_season else f"{prefix} / {st}"
            else:
                st_display = season_code or st

        # 防回流：打断“分享”触发词（零宽字符），避免回执被再次解析。
        lines.append(f"📦 分\u200b享：{st_display}{pwd_badge}")

    # Subscription title/year
    icon, mlabel = _human_media_type(media_type)
    y2 = _fmt_year(sub_year)
    t2 = str(sub_title or "").strip() or (f"TMDB {int(tmdb_id)}")
    # 防回流：打断“订阅”触发词（零宽字符），避免回执被再次解析。
    lines.append(f"{icon} 订\u200b阅：{t2}{f' ({y2})' if y2 else ''} · {mlabel}")

    # TMDB id + season
    ss = _fmt_season(season)
    # 防回流：打断“TMDB”触发词（零宽字符），避免回执被再次解析。
    lines.append(f"🆔 T\u200bMDB：{int(tmdb_id)}{f' · {ss}' if ss else ''}")

    # Clickable share url
    lines.append(f"🔗 {share_url.strip()}")
    return "\n".join([x for x in lines if str(x or "").strip()])


def _format_candidate_line(idx: int, c: Dict[str, Any]) -> str:
    """Formatted candidate line for share-pick UI.

    NOTE: This line is rendered as HTML (parse_mode=HTML) when it contains an
    <a href=...> tag, so we must escape dynamic text.
    """
    import html as _html

    title_raw = str(c.get("title") or "").strip()
    year = str(c.get("year") or "").strip()
    mt = str(c.get("media_type") or "movie").strip().lower()
    rating = c.get("rating")

    title = _html.escape(title_raw) if title_raw else ""
    icon = "📺" if mt == "tv" else "🎬"
    parts = [
        f"{idx+1}. {icon} {title}" if title else f"{idx+1}. {icon} TMDB {int(c.get('tmdb_id') or 0)}"
    ]
    if year:
        parts.append(f"({_html.escape(year)})")
    if isinstance(rating, (int, float)):
        parts.append(f"⭐{float(rating):.1f}")

    # Add a compact clickable TMDB link (avoids long URL wrapping).
    try:
        tid = int(c.get("tmdb_id") or c.get("id") or 0)
    except Exception:
        biz.detail(
            "ℹ️ [TMDB ID解析]失败：无法从候选项数据中提取有效的 TMDB ID。"
            "可能原因：数据结构异常、字段缺失、类型不匹配。"
            "影响：该候选项将不显示 TMDB 链接，用户无法直接跳转查看详情",
            exc_info=True
        )
        tid = 0
    if tid > 0:
        url = get_tmdb_detail_url(mt, tid)
        parts.append(f"<a href=\"{_html.escape(url)}\">TMDB</a>")
    return " ".join([p for p in parts if str(p or "").strip()]).strip()


def _extract_share_fragment_hint(share_url: str) -> str:
    """Try to get a title-ish hint from URL fragment.

    Many clients copy links in the form:
      https://115cdn.com/s/xxxx?password=abcd#%20Title.2025.S01...

    The fragment is not used by the server, but it is very useful for TMDB search.
    """
    u = (share_url or "").strip()
    if not u:
        return ""
    try:
        p = urlparse(u)
        frag = unquote(p.fragment or "").strip()
    except Exception:
        biz.detail(
            "ℹ️ [URL片段解析]失败：无法从分享链接中提取 URL 片段提示信息。"
            "可能原因：URL 格式异常、解析库错误、编码问题。"
            "影响：无法利用 URL 片段中的标题信息辅助 TMDB 搜索，匹配准确度可能降低",
            exc_info=True
        )
        return ""
    if not frag:
        return ""
    # Clean up common noise
    frag = frag.replace("115App", " ")
    frag = re.sub(r"\s+", " ", frag).strip()

    # Some clients append long Chinese tips/ads after the release name.
    # If we already have a decent prefix (usually English release name), cut at the first CJK char.
    m = re.search(r"[一-鿿]", frag)
    if m and m.start() >= 12:
        frag = frag[: m.start()].strip(" _-#")

    # Avoid extremely long fragments
    if len(frag) > 240:
        frag = frag[:240]
    return frag.strip()



