from __future__ import annotations

from dataclasses import dataclass, field

from core.logging import get_biz_logger
from crawler.utils.anti_bot import extract_sehuatang_safeid, looks_like_challenge, looks_like_sehuatang_safe_gate

try:
    from bs4 import BeautifulSoup  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    BeautifulSoup = None  # type: ignore


_LOGIN_MARKERS = (
    "需要登录",
    "需要登錄",
    "请先登录",
    "請先登錄",
    "请先登入",
    "請先登入",
    "登录后",
    "登錄後",
    "登入後",
    "您必须登录",
    "您必須登錄",
    "您必须登入",
    "您必須登入",
    "尚未登錄",
    "尚未登录",
    "尚未登入",
)
_X1080X_DETAIL_LOGIN_BODY_MARKERS = ("尚未登录", "请先登录", "需要登录", "您必须登录", "登录后", "登录")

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


def _normalize_forum_purpose(purpose: str, url: str | None = None) -> str:
    normalized = str(purpose or "").strip().lower()
    if normalized in {"list", "detail"}:
        return normalized

    low_url = str(url or "").strip().lower()
    if "forumdisplay" in low_url:
        return "list"
    if "viewthread" in low_url or "thread-" in low_url or "archiver=1" in low_url:
        return "detail"
    return normalized


def _has_meaningful_text(node, *, min_len: int = 16) -> bool:
    if node is None:
        return False
    try:
        text = node.get_text(" ", strip=True)
    except Exception:
        text = str(node or "").strip()
    return len(text) >= min_len


def _looks_like_x1080x_detail_login_body(text: str) -> bool:
    payload = str(text or "").strip()
    if not payload:
        return False

    return any(marker in payload for marker in _X1080X_DETAIL_LOGIN_BODY_MARKERS)


def has_x1080x_positive_signal(html: str, purpose: str = "page", url: str | None = None) -> bool:
    raw = str(html or "")
    if not raw.strip():
        return False

    normalized_purpose = _normalize_forum_purpose(purpose, url)
    lowered = raw.lower()

    if normalized_purpose == "detail":
        if "magnet:?xt=urn:btih:" in lowered:
            return True

        soup = _soup(raw)
        if soup is None:
            has_title = 'id="thread_subject"' in lowered or "id='thread_subject'" in lowered
            has_body = "id='postmessage_" in lowered or 'id="postmessage_' in lowered or 'class="t_f"' in lowered or "class='t_f'" in lowered
            return has_title and has_body and not _looks_like_x1080x_detail_login_body(raw)

        title = soup.select_one("span#thread_subject")
        body = (
            soup.select_one("td[id^='postmessage_']") or soup.select_one("div[id^='postmessage_']") or soup.select_one("td.t_f") or soup.select_one("div.t_f")
        )
        if title is not None and _has_meaningful_text(title, min_len=2) and _has_meaningful_text(body):
            try:
                body_text = body.get_text(" ", strip=True) if body is not None else ""
            except Exception:
                body_text = str(body or "").strip()
            if _looks_like_x1080x_detail_login_body(body_text):
                return False
            return True
        return False

    if normalized_purpose == "list":
        soup = _soup(raw)
        if soup is None:
            list_markers = (
                'id="threadlist"',
                "id='threadlist'",
                'id="threadlisttableid"',
                "id='threadlisttableid'",
                "normalthread_",
                'class="s xst"',
                "class='s xst'",
            )
            return any(marker in lowered for marker in list_markers)

        return bool(
            soup.select_one("div#threadlist")
            or soup.select_one("table#threadlisttableid")
            or soup.select_one("tbody[id^='normalthread_']")
            or soup.select_one("li[id^='normalthread_']")
            or soup.select_one("a.s.xst")
        )

    return False


def has_t66y_positive_signal(html: str, purpose: str = "page") -> bool:
    raw = str(html or "")
    if not raw.strip():
        return False

    normalized_purpose = _normalize_forum_purpose(purpose)
    lowered = raw.lower()

    if normalized_purpose == "detail":
        if detect_login_wall(raw):
            return False

        soup = _soup(raw)
        if soup is not None:
            body = soup.select_one("#read_tpc") or soup.select_one("#conttpc") or soup.select_one(".tpc_content")
            body_text = body.get_text(" ", strip=True) if body is not None else ""
            if detect_login_wall(body_text):
                return False
            return _has_meaningful_text(body)

        detail_body_markers = (
            'id="read_tpc"',
            "id='read_tpc'",
            'id="conttpc"',
            "id='conttpc'",
            "tpc_content",
        )
        return any(marker in lowered for marker in detail_body_markers)

    if normalized_purpose == "list":
        list_markers = (
            'class="tr3 t_one"',
            "class='tr3 t_one'",
            "htm_data/",
            "read.php?tid=",
        )
        return any(marker in lowered for marker in list_markers)

    return False


def _sehuatang_safe_gate_assessment(payload: str) -> PageAssessment | None:
    if not looks_like_sehuatang_safe_gate(payload):
        return None
    signals = ["safe_gate"]
    if extract_sehuatang_safeid(payload):
        signals.append("safeid_seen")
    return PageAssessment(blocker="safe_gate", success=False, signals=signals)


def _assess_sehuatang_list_without_soup(payload: str) -> PageAssessment:
    if "normalthread_" in payload:
        return PageAssessment(blocker="ok", success=True, signals=["thread_rows"])
    if detect_login_wall(payload):
        return PageAssessment(blocker="login_wall", success=False, signals=["login_wall"])
    safe_gate = _sehuatang_safe_gate_assessment(payload)
    if safe_gate is not None:
        return safe_gate
    if looks_like_challenge(payload):
        return PageAssessment(blocker="challenge", success=False, signals=["challenge_page"])
    if "mod=viewthread" in payload and "tid=" in payload:
        return PageAssessment(blocker="ok", success=True, signals=["mobile_links_only"])
    return PageAssessment(blocker="selector_miss", success=False, signals=["no_thread_rows"])


def _assess_sehuatang_list_with_soup(raw: str, soup) -> PageAssessment:  # type: ignore[no-untyped-def]
    rows = soup.select("tbody[id^='normalthread_']")
    if rows:
        return PageAssessment(blocker="ok", success=True, signals=["thread_rows"])

    text = soup.get_text(" ", strip=True)
    if detect_login_wall(text):
        return PageAssessment(blocker="login_wall", success=False, signals=["login_wall"])
    safe_gate = _sehuatang_safe_gate_assessment(raw)
    if safe_gate is not None:
        return safe_gate
    if looks_like_challenge(raw):
        return PageAssessment(blocker="challenge", success=False, signals=["challenge_page"])

    links = soup.select("a[href*='mod=viewthread'][href*='tid=']")
    if links:
        return PageAssessment(blocker="ok", success=True, signals=["mobile_links_only"])

    return PageAssessment(blocker="selector_miss", success=False, signals=["no_thread_rows"])


def assess_sehuatang_list_page(html: str) -> PageAssessment:
    raw = str(html or "")
    if not raw.strip():
        return PageAssessment(blocker="empty", success=False, signals=["empty_html"])

    soup = _soup(raw)
    if soup is None:
        return _assess_sehuatang_list_without_soup(raw)
    return _assess_sehuatang_list_with_soup(raw, soup)


def _assess_sehuatang_detail_without_soup(payload: str) -> PageAssessment:
    has_title = "thread_subject" in payload
    has_body = "postmessage_" in payload or 'class="t_f"' in payload or "class='t_f'" in payload
    if has_title and has_body:
        return PageAssessment(blocker="ok", success=True, signals=["thread_subject", "post_body"])
    if detect_login_wall(payload):
        return PageAssessment(blocker="login_wall", success=False, signals=["login_wall"])
    safe_gate = _sehuatang_safe_gate_assessment(payload)
    if safe_gate is not None:
        return safe_gate
    if looks_like_challenge(payload):
        return PageAssessment(blocker="challenge", success=False, signals=["challenge_page"])
    return PageAssessment(blocker="selector_miss", success=False, signals=["detail_dom_missing"])


def _assess_sehuatang_detail_with_soup(raw: str, soup) -> PageAssessment:  # type: ignore[no-untyped-def]
    title = soup.select_one("span#thread_subject")
    body = soup.select_one("td[id^='postmessage_']") or soup.select_one("td.t_f")
    if title and body:
        return PageAssessment(blocker="ok", success=True, signals=["thread_subject", "post_body"])

    text = soup.get_text(" ", strip=True)
    if detect_login_wall(text):
        return PageAssessment(blocker="login_wall", success=False, signals=["login_wall"])
    safe_gate = _sehuatang_safe_gate_assessment(raw)
    if safe_gate is not None:
        return safe_gate
    if looks_like_challenge(raw):
        return PageAssessment(blocker="challenge", success=False, signals=["challenge_page"])

    return PageAssessment(blocker="selector_miss", success=False, signals=["detail_dom_missing"])


def assess_sehuatang_detail_page(html: str) -> PageAssessment:
    raw = str(html or "")
    if not raw.strip():
        return PageAssessment(blocker="empty", success=False, signals=["empty_html"])

    soup = _soup(raw)
    if soup is None:
        return _assess_sehuatang_detail_without_soup(raw)
    return _assess_sehuatang_detail_with_soup(raw, soup)
