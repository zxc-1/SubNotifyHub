from __future__ import annotations

from pathlib import Path

from crawler.utils.anti_bot import extract_magnets, looks_like_challenge
from crawler.utils.page_signals import assess_sehuatang_detail_page, assess_sehuatang_list_page, detect_login_wall

_FIXTURES = Path(__file__).parent / "fixtures" / "sehuatang"


def _read(name: str) -> str:
    return (_FIXTURES / name).read_text(encoding="utf-8")


def test_looks_like_challenge_identifies_cloudflare_placeholder() -> None:
    assert looks_like_challenge(_read("forum_list_challenge.html")) is True


def test_detect_login_wall_understands_common_forum_markers() -> None:
    assert detect_login_wall("请先登录后继续访问，您必须登录") is True
    assert detect_login_wall("这里是正常正文") is False


def test_assess_sehuatang_list_page_classifies_success_login_and_mobile_cases() -> None:
    ok = assess_sehuatang_list_page(_read("forum_list_ok.html"))
    assert ok.success is True
    assert ok.blocker == "ok"
    assert "thread_rows" in ok.signals

    login = assess_sehuatang_list_page(_read("forum_list_login_wall.html"))
    assert login.success is False
    assert login.blocker == "login_wall"

    mobile = assess_sehuatang_list_page(_read("forum_list_mobile_only.html"))
    assert mobile.success is False
    assert mobile.blocker == "selector_miss"
    assert "mobile_links_only" in mobile.signals


def test_assess_sehuatang_detail_page_classifies_success_and_missing_dom() -> None:
    ok = assess_sehuatang_detail_page(_read("thread_detail_ok.html"))
    assert ok.success is True
    assert ok.blocker == "ok"
    assert ok.signals == ["thread_subject", "post_body"]

    missing = assess_sehuatang_detail_page(_read("thread_detail_login_wall.html"))
    assert missing.success is False
    assert missing.blocker == "login_wall"


def test_assess_pages_do_not_false_positive_login_wall_when_key_dom_exists() -> None:
    list_html = """
    <html><body>
      <div>您需要登录后才可以发帖</div>
      <tbody id="normalthread_1"><tr><td>ok</td></tr></tbody>
    </body></html>
    """
    detail_html = """
    <html><body>
      <div>您需要登录后才可以回帖</div>
      <span id="thread_subject">subject</span>
      <td id="postmessage_1">正文 magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678</td>
    </body></html>
    """
    list_assess = assess_sehuatang_list_page(list_html)
    detail_assess = assess_sehuatang_detail_page(detail_html)
    assert list_assess.success is True
    assert list_assess.blocker == "ok"
    assert detail_assess.success is True
    assert detail_assess.blocker == "ok"


def test_extract_magnets_unescapes_entities_and_deduplicates() -> None:
    text = (
        "磁链一 magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678&amp;dn=test "
        "重复 magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678&amp;dn=test"
    )
    magnets = extract_magnets(text)
    assert magnets == ["magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678&dn=test"]
