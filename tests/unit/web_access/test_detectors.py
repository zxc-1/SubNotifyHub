from __future__ import annotations

from crawler.utils.page_signals import has_x1080x_positive_signal
from web_access.detectors import Detector
from web_access.models import PageRequest, PageSnapshot


def test_detector_treats_resolved_forum_page_with_login_link_as_success() -> None:
    detector = Detector()
    request = PageRequest(
        source="x1080x",
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        purpose="list",
        wait_selector="div#threadlist, li[id^='normalthread_'], table#threadlisttableid",
    )
    snapshot = PageSnapshot(
        ok=False,
        url=request.url,
        final_url=f"{request.url}&__cf_chl_tk=abc",
        mode="stealth",
        status=None,
        html=(
            "<html><head><title>BT综合区 - x1080x.com - Powered by Discuz!</title></head>"
            "<body><div id='threadlist'>ok</div>"
            "<a href='member.php?mod=logging&action=login'>登录</a></body></html>"
        ),
        text="BT 综合区 登录",
        title="BT综合区 - x1080x.com - Powered by Discuz!",
        metadata={
            "selector_found": True,
            "selector_wait_attempted": True,
            "challenge_detected": True,
            "challenge_resolved": True,
            "challenge_clearance_seen": True,
        },
        errors=[],
    )

    assert detector.classify(snapshot, request) == "success"


def test_detector_keeps_real_login_wall_as_login() -> None:
    detector = Detector()
    request = PageRequest(
        source="x1080x",
        url="https://agaghhh.cc/forum.php?mod=viewthread&tid=123",
        purpose="detail",
        wait_selector="body",
    )
    snapshot = PageSnapshot(
        ok=False,
        url=request.url,
        final_url="https://agaghhh.cc/member.php?mod=logging&action=login",
        mode="http",
        status=200,
        html="<html><body><form><input type='password'></form><div>请先登录后继续访问</div></body></html>",
        text="请先登录后继续访问",
        title="用户登录",
        metadata={},
        errors=[],
    )

    assert detector.classify(snapshot, request) == "login"


def test_detector_treats_x1080x_guest_visible_list_page_without_challenge_metadata_as_success() -> None:
    detector = Detector()
    request = PageRequest(
        source="x1080x",
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        purpose="list",
        wait_selector="div#threadlist, li[id^='normalthread_'], table#threadlisttableid",
    )
    snapshot = PageSnapshot(
        ok=False,
        url=request.url,
        final_url=request.url,
        mode="http",
        status=200,
        html=(
            "<html><head><title>BT综合区 - x1080x.com - Powered by Discuz!</title></head>"
            "<body>"
            "<div class='h'>您尚未登录 <a href='member.php?mod=logging&action=login'>登录</a></div>"
            "<table id='threadlisttableid'><tbody id='normalthread_123'>"
            "<tr><td><a class='s xst' href='forum.php?mod=viewthread&tid=123'>帖子一</a></td></tr>"
            "</tbody></table>"
            "</body></html>"
        ),
        text="BT综合区 您尚未登录 帖子一",
        title="BT综合区 - x1080x.com - Powered by Discuz!",
        metadata={},
        errors=[],
    )

    assert detector.classify(snapshot, request) == "success"


def test_has_x1080x_positive_signal_rejects_structured_detail_weak_login_summary_without_magnet() -> None:
    html = (
        "<html><head><title>测试标题 - x1080x.com - Powered by Discuz!</title></head>"
        "<body>"
        "<span id='thread_subject'>测试标题</span>"
        "<td id='postmessage_1' class='t_f'>您尚未登录，登录后可查看更多帖子内容并回复主题，当前仅显示摘要。</td>"
        "</body></html>"
    )

    assert (
        has_x1080x_positive_signal(
            html,
            purpose="detail",
            url="https://agaghhh.cc/forum.php?mod=viewthread&tid=789",
        )
        is False
    )


def test_detector_classifies_structured_x1080x_detail_login_wall_as_login() -> None:
    detector = Detector()
    request = PageRequest(
        source="x1080x",
        url="https://agaghhh.cc/forum.php?mod=viewthread&tid=789",
        purpose="detail",
        wait_selector="body",
    )
    snapshot = PageSnapshot(
        ok=False,
        url=request.url,
        final_url=request.url,
        mode="http",
        status=200,
        html=(
            "<html><head><title>测试标题 - x1080x.com - Powered by Discuz!</title></head>"
            "<body>"
            "<span id='thread_subject'>测试标题</span>"
            "<td id='postmessage_1' class='t_f'>您尚未登录，登录后可查看更多帖子内容并回复主题，当前仅显示摘要。</td>"
            "</body></html>"
        ),
        text="测试标题 您尚未登录，登录后可查看更多帖子内容并回复主题，当前仅显示摘要。",
        title="测试标题 - x1080x.com - Powered by Discuz!",
        metadata={},
        errors=[],
    )

    assert detector.classify(snapshot, request) == "login"


def test_detector_treats_x1080x_detail_with_visible_magnet_despite_strong_login_copy_as_success() -> None:
    detector = Detector()
    request = PageRequest(
        source="x1080x",
        url="https://agaghhh.cc/forum.php?mod=viewthread&tid=123",
        purpose="detail",
        wait_selector="body",
    )
    snapshot = PageSnapshot(
        ok=False,
        url=request.url,
        final_url=request.url,
        mode="http",
        status=200,
        html=(
            "<html><head><title>测试标题 - x1080x.com - Powered by Discuz!</title></head>"
            "<body>"
            "<div>备用网址</div>"
            "<div>magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678&dn=demo</div>"
            "<div>请先登录后可收藏本帖</div>"
            "</body></html>"
        ),
        text="测试标题 magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678 请先登录后可收藏本帖",
        title="测试标题 - x1080x.com - Powered by Discuz!",
        metadata={},
        errors=[],
    )

    assert detector.classify(snapshot, request) == "success"


def test_detector_keeps_x1080x_login_wall_with_discuz_markers_as_login() -> None:
    detector = Detector()
    request = PageRequest(
        source="x1080x",
        url="https://agaghhh.cc/forum.php?mod=viewthread&tid=456",
        purpose="detail",
        wait_selector="body",
    )
    snapshot = PageSnapshot(
        ok=False,
        url=request.url,
        final_url=request.url,
        mode="http",
        status=200,
        html=(
            "<html><head><title>测试页 - x1080x.com - Powered by Discuz!</title></head>"
            "<body><div>请先登录后继续访问 forum.php?mod=viewthread&tid=456</div></body></html>"
        ),
        text="请先登录后继续访问 forum.php?mod=viewthread&tid=456",
        title="测试页 - x1080x.com - Powered by Discuz!",
        metadata={},
        errors=[],
    )

    assert detector.classify(snapshot, request) == "login"


def test_detector_does_not_treat_x1080x_archiver_detail_shell_as_success() -> None:
    detector = Detector()
    request = PageRequest(
        source="x1080x",
        url="https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid=999",
        purpose="detail",
        wait_selector="body",
    )
    snapshot = PageSnapshot(
        ok=False,
        url=request.url,
        final_url=request.url,
        mode="http",
        status=200,
        html=("<html><head><title>测试页 - x1080x.com - Powered by Discuz!</title></head><body>forum.php?archiver=1&mod=viewthread&tid=999</body></html>"),
        text="forum.php?archiver=1&mod=viewthread&tid=999",
        title="测试页 - x1080x.com - Powered by Discuz!",
        metadata={},
        errors=[],
    )

    assert (
        has_x1080x_positive_signal(
            snapshot.html or "",
            purpose="detail",
            url=request.url,
        )
        is False
    )
    assert detector.classify(snapshot, request) == "unknown"


def test_detector_treats_sehuatang_detail_with_visible_thread_dom_as_success() -> None:
    detector = Detector()
    request = PageRequest(
        source="sehuatang",
        url="https://sehuatang.org/thread-3366044-1-1.html",
        purpose="detail",
        wait_selector="span#thread_subject",
    )
    snapshot = PageSnapshot(
        ok=False,
        url=request.url,
        final_url=request.url,
        mode="stealth",
        status=None,
        html=(
            "<html><head><title>高薪招聘破解高手 - 98堂[原色花堂] - Powered by Discuz!</title></head>"
            "<body>"
            "<span id='thread_subject'>高薪招聘破解高手</span>"
            "<td id='postmessage_1' class='t_f'>这是正文，登录后可收藏。</td>"
            "<a href='member.php?mod=logging&action=login'>登录</a>"
            "</body></html>"
        ),
        text="高薪招聘破解高手 这是正文 登录后可收藏 登录",
        title="高薪招聘破解高手 - 98堂[原色花堂] - Powered by Discuz!",
        metadata={
            "selector_found": True,
            "selector_wait_attempted": True,
            "challenge_detected": False,
            "challenge_resolved": True,
        },
        errors=[],
    )

    assert detector.classify(snapshot, request) == "success"


def test_detector_treats_t66y_guest_visible_list_page_as_success() -> None:
    detector = Detector()
    request = PageRequest(
        source="t66y",
        url="https://t66y.com/thread0806.php?fid=2",
        purpose="list",
        wait_selector="body",
    )
    snapshot = PageSnapshot(
        ok=False,
        url=request.url,
        final_url=request.url,
        mode="http",
        status=200,
        html=(
            "<html><head><title>亞洲無碼原創區 | 草榴社區 - t66y.com</title></head>"
            "<body>"
            "<div class='h guide'>您尚未 <a href='/login.php'>登錄</a> | <a href='/register.php'>註冊</a></div>"
            "<table><tr class='tr3 t_one'><td><h3><a href='/htm_data/2603/2/7178150.html'>帖子一</a></h3></td></tr></table>"
            "</body></html>"
        ),
        text="亞洲無碼原創區 您尚未 登錄 註冊 帖子一",
        title="亞洲無碼原創區 | 草榴社區 - t66y.com",
        metadata={},
        errors=[],
    )

    assert detector.classify(snapshot, request) == "success"
