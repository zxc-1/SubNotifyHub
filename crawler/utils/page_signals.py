from __future__ import annotations

from dataclasses import dataclass, field

from core.logging import get_biz_logger
from crawler.utils.anti_bot import looks_like_challenge

try:
    from bs4 import BeautifulSoup  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    BeautifulSoup = None  # type: ignore


_LOGIN_MARKERS = ("需要登录", "请先登录", "登录后", "您必须登录")

biz = get_biz_logger(__name__)


@dataclass(slots=True)
class PageAssessment:
    blocker: str
    success: bool
    signals: list[str] = field(default_factory=list)


def detect_login_wall(text: str) -> bool:
    payload = str(text or "")
    return any(marker in payload for marker in _LOGIN_MARKERS)


def _soup(html: str):
    if BeautifulSoup is None:
        biz.warn(
            "⚠️ 页面信号评估已降级：未安装 BeautifulSoup，当前仅能使用字符串特征判断页面状态，请安装 beautifulsoup4。",
            影响="页面评估精度会下降，可能更依赖关键词和 HTML 片段判断。",
            建议="请安装 beautifulsoup4 以恢复 DOM 级别判断能力。",
        )
        return None
    try:
        return BeautifulSoup(html or "", "html.parser")
    except Exception as e:
        biz.warn(
            "⚠️ 页面信号评估解析 HTML 失败：已回退到字符串特征判断，请检查 HTML 内容和 BeautifulSoup 解析兼容性。",
            HTML长度=len(str(html or "")),
            影响="页面 blocker/success 识别精度可能下降，但不会静默跳过。",
            建议="请检查页面 HTML 是否损坏，或排查 BeautifulSoup/解析器兼容性问题。",
            exc=e,
        )
        return None


def assess_sehuatang_list_page(html: str) -> PageAssessment:
    raw = str(html or "")
    if not raw.strip():
        return PageAssessment(blocker="empty", success=False, signals=["empty_html"])

    soup = _soup(raw)
    if soup is None:
        payload = raw
        if "normalthread_" in payload:
            return PageAssessment(blocker="ok", success=True, signals=["thread_rows"])
        if "mod=viewthread" in payload and "tid=" in payload:
            return PageAssessment(blocker="selector_miss", success=False, signals=["mobile_links_only"])
        if detect_login_wall(payload):
            return PageAssessment(blocker="login_wall", success=False, signals=["login_wall"])
        if looks_like_challenge(payload):
            return PageAssessment(blocker="challenge", success=False, signals=["challenge_page"])
        return PageAssessment(blocker="selector_miss", success=False, signals=["no_thread_rows"])

    rows = soup.select("tbody[id^='normalthread_']")
    if rows:
        return PageAssessment(blocker="ok", success=True, signals=["thread_rows"])

    links = soup.select("a[href*='mod=viewthread'][href*='tid=']")
    if links:
        return PageAssessment(blocker="selector_miss", success=False, signals=["mobile_links_only"])

    text = soup.get_text(" ", strip=True)
    if detect_login_wall(text):
        return PageAssessment(blocker="login_wall", success=False, signals=["login_wall"])
    if looks_like_challenge(raw):
        return PageAssessment(blocker="challenge", success=False, signals=["challenge_page"])

    return PageAssessment(blocker="selector_miss", success=False, signals=["no_thread_rows"])


def assess_sehuatang_detail_page(html: str) -> PageAssessment:
    raw = str(html or "")
    if not raw.strip():
        return PageAssessment(blocker="empty", success=False, signals=["empty_html"])

    soup = _soup(raw)
    if soup is None:
        payload = raw
        has_title = "thread_subject" in payload
        has_body = "postmessage_" in payload or 'class="t_f"' in payload or "class='t_f'" in payload
        if has_title and has_body:
            return PageAssessment(blocker="ok", success=True, signals=["thread_subject", "post_body"])
        if detect_login_wall(payload):
            return PageAssessment(blocker="login_wall", success=False, signals=["login_wall"])
        if looks_like_challenge(payload):
            return PageAssessment(blocker="challenge", success=False, signals=["challenge_page"])
        return PageAssessment(blocker="selector_miss", success=False, signals=["detail_dom_missing"])

    title = soup.select_one("span#thread_subject")
    body = soup.select_one("td[id^='postmessage_']") or soup.select_one("td.t_f")
    if title and body:
        return PageAssessment(blocker="ok", success=True, signals=["thread_subject", "post_body"])

    text = soup.get_text(" ", strip=True)
    if detect_login_wall(text):
        return PageAssessment(blocker="login_wall", success=False, signals=["login_wall"])
    if looks_like_challenge(raw):
        return PageAssessment(blocker="challenge", success=False, signals=["challenge_page"])

    return PageAssessment(blocker="selector_miss", success=False, signals=["detail_dom_missing"])
