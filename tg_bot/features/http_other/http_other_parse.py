from __future__ import annotations

"""Pure parsing / rendering helpers for http_other."""
from core.logging import get_biz_logger
biz = get_biz_logger(__name__)


from typing import List, Set, Tuple
from urllib.parse import urlparse

_POS_KEYS = ("直达", "下载", "链接", "download", "direct")
_NEG_KEYS = ("网址", "网站", "官网", "推广", "广告")

_SHORT_DOMAINS = {
    "t.co",
    "bit.ly",
    "tinyurl.com",
    "goo.gl",
    "t.ly",
    "is.gd",
    "cutt.ly",
    "reurl.cc",
    "pse.is",
    "s.id",
    "rb.gy",
    "shorturl.at",
    "dwz.cn",
    "suo.im",
    "adf.ly",
}

def _safe_domain(u: str) -> str:
    try:
        p = urlparse(u)
        return (p.netloc or "").lower().strip()
    except (ValueError, TypeError) as e:
        biz.detail("解析域名失败", url=u[:50] if u else "N/A", reason=type(e).__name__)
        return ""


def _short_url(u: str, *, max_len: int = 78) -> str:
    u = str(u or "").strip()
    if not u:
        return ""
    # Prefer domain + path, strip query for readability
    try:
        p = urlparse(u)
        base = (p.netloc or "").strip()
        path = (p.path or "").strip()
        if p.scheme and base:
            s = f"{p.scheme}://{base}{path}"
        else:
            s = u
        if len(s) > max_len:
            return s[: max_len - 1] + "…"
        return s
    except (ValueError, TypeError) as e:
        biz.detail("缩短URL失败，使用原始URL", url=u[:30] if u else "N/A", reason=type(e).__name__)
        return (u[: max_len - 1] + "…") if len(u) > max_len else u


def _is_short_or_ad_domain(domain: str) -> bool:
    d = (domain or "").lower().strip()
    if not d:
        return False
    if d in _SHORT_DOMAINS:
        return True
    # common short-link patterns
    if d.count(".") == 1 and len(d) <= 6:
        return True
    return False


def _classify_h_url(u: str, ctx: str) -> Tuple[str, bool]:
    """Return (group, default_checked).

    group: rec / maybe / ad
    """
    u = (u or "").strip()
    ctx0 = (ctx or "").strip().lower()
    dom = _safe_domain(u)

    # Domain shorteners / ad-ish => force not checked
    if _is_short_or_ad_domain(dom):
        return "ad", False

    # Strong negative keywords near the url
    if any(k in ctx0 for k in _NEG_KEYS):
        return "ad", False

    # Field-label bias: "网址:" near url => not checked; "链接:" near url => checked
    if "网址" in ctx0 and "链接" not in ctx0:
        # If both are present, we don't blindly mark ad.
        return "ad", False

    # File-ish suffix or download-ish path
    low = u.lower()
    if any(ext in low for ext in (".torrent", ".mkv", ".mp4", ".avi", ".zip", ".rar", ".7z", ".iso")):
        return "rec", True
    if any(k in ctx0 for k in _POS_KEYS):
        return "rec", True
    if any(k in low for k in ("download", "/dl", "file=", "attachment")):
        return "rec", True

    return "maybe", False


def _group_counts(groups: List[str]) -> Tuple[int, int, int]:
    rec = sum(1 for g in groups if g == "rec")
    maybe = sum(1 for g in groups if g == "maybe")
    ad = sum(1 for g in groups if g == "ad")
    return rec, maybe, ad

def _render_summary_text(share_n: int, h_n: int) -> str:
    return (
        "🔗 链接汇总\n"
        f"\n✅ 已识别 115 分享 {share_n} 条，已自动处理。\n"
        f"🌐 检测到网页链接 {h_n} 条（可能是官网/广告/直达）。\n"
        "\n为避免误提交，网页链接不会自动离线。\n"
        "请点击『⬇️ 预览离线』确认要提交的直达/下载链接。"
    )


def _render_preview_text(urls: List[str], groups: List[str], sel: Set[int], page: int, page_items: List[int]) -> str:
    rec_n, maybe_n, ad_n = _group_counts(groups)
    total = len(urls)
    picked = len(sel)

    lines: List[str] = []
    lines.append("⬇️ 离线预览（仅 H 集合）")
    lines.append(f"推荐 {rec_n}｜可能 {maybe_n}｜疑似推广 {ad_n}")
    lines.append(f"已勾选：{picked}/{total}")
    lines.append("")

    for idx in page_items:
        g = groups[idx] if idx < len(groups) else "maybe"
        badge = "✅" if g == "rec" else ("🚫" if g == "ad" else "❓")
        mark = "☑️" if idx in sel else "⬜️"
        lines.append(f"{mark} {idx + 1}. {badge} {_short_url(urls[idx])}")

    return "\n".join(lines).strip()


def _render_plan_text(urls: List[str], sel: Set[int]) -> str:
    picked = sorted(list(sel))
    if not picked:
        return "📋 计划\n\n未勾选任何链接。请返回预览选择需要提交的条目。"

    lines: List[str] = []
    lines.append("📋 计划")
    lines.append(f"\n将提交 {len(picked)} 条离线任务：\n")

    # Avoid TG 4096 limit; show up to 18 lines
    for idx in picked[:18]:
        lines.append(f"- {idx + 1}. {_short_url(urls[idx])}")
    if len(picked) > 18:
        lines.append(f"… 还有 {len(picked) - 18} 条未展示")

    return "\n".join(lines).strip()



# ---- Public names expected by legacy/orchestrator code (compat wrappers) ----

def classify_url(u: str, ctx: str):
    return _classify_h_url(u, ctx)

def build_summary_text(share_n: int, h_n: int) -> str:
    return _render_summary_text(share_n, h_n)

def build_preview_text(urls: List[str], groups: List[str], sel: Set[int], page: int, page_items: List[int]) -> str:
    return _render_preview_text(urls, groups, sel, page, page_items)

def build_plan_text(urls: List[str], selected: Set[int]) -> str:
    return _render_plan_text(urls, selected)

# expose short_url for ui callers
short_url = _short_url
