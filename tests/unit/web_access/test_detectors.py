from __future__ import annotations

from crawler.utils.page_signals import assess_sehuatang_list_page, has_t66y_positive_signal, has_x1080x_positive_signal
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


def test_detector_treats_x1080x_guest_visible_list_page_with_password_box_as_success() -> None:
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
        mode="stealth",
        status=200,
        html=(
            "<html><head><title>BT综合区 - x1080x.com - Powered by Discuz!</title></head>"
            "<body>"
            "<form id='lsform'><input type='text' name='username'><input type='password' name='password'></form>"
            "<table id='threadlisttableid'><tbody id='normalthread_123'>"
            "<tr><td><a class='s xst' href='forum.php?mod=viewthread&tid=123'>帖子一</a></td></tr>"
            "</tbody></table>"
            "</body></html>"
        ),
        text="BT综合区 帖子一",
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


def test_has_t66y_positive_signal_accepts_conttpc_and_extra_tpc_content_classes() -> None:
    html = (
        "<html><body><div class='tpc_content do_not_catch' id='conttpc'>【影片名稱】：測試帖子<br>https://www.rmdown.com/link.php?hash=abc</div></body></html>"
    )

    assert has_t66y_positive_signal(html, purpose="detail") is True


def test_detector_treats_t66y_http_detail_with_conttpc_as_success() -> None:
    detector = Detector()
    request = PageRequest(
        source="t66y",
        url="https://t66y.com/htm_data/2605/26/7261777.html",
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
            "<html><head><title>測試帖子 - 草榴社區 - t66y.com</title></head>"
            "<body><div class='tpc_content do_not_catch' id='conttpc'>"
            "【影片名稱】：測試帖子<br>https://www.rmdown.com/link.php?hash=abc"
            "</div></body></html>"
        ),
        text="測試帖子 【影片名稱】：測試帖子 https://www.rmdown.com/link.php?hash=abc",
        title="測試帖子 - 草榴社區 - t66y.com",
        metadata={},
        errors=[],
    )

    assert detector.classify(snapshot, request) == "success"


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


def test_detector_treats_sehuatang_mobile_list_wait_selector_miss_as_success() -> None:
    detector = Detector()
    request = PageRequest(
        source="sehuatang",
        url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        purpose="list",
        wait_selector="tbody[id^='normalthread_']",
    )
    snapshot = PageSnapshot(
        ok=False,
        url=request.url,
        final_url=f"{request.url}&mobile=2",
        mode="stealth",
        status=200,
        html=(
            "<html><head><title>色花堂 - 手机版列表</title></head>"
            "<body><ul class='threadlist'>"
            "<li><a href='forum.php?mod=viewthread&tid=2001&mobile=2'>移动版帖子一</a>"
            "<span class='date'>2026-03-09</span></li>"
            "<li><a href='forum.php?mod=viewthread&tid=2002&mobile=2'>移动版帖子二</a>"
            "<span class='date'>2026-03-08</span></li>"
            "</ul></body></html>"
        ),
        text="移动版帖子一 2026-03-09 移动版帖子二 2026-03-08",
        title="色花堂 - 手机版列表",
        metadata={
            "selector_found": False,
            "selector_wait_attempted": True,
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


def test_detector_classifies_sehuatang_safe_cf_js_page_as_challenge() -> None:
    detector = Detector()
    request = PageRequest(
        source="sehuatang",
        url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        purpose="list",
        wait_selector="tbody[id^='normalthread_']",
    )
    html = (
        '<!DOCTYPE HTML><html><head><meta charset="utf-8"><title>泰戈尔</title>'
        '<link rel="stylesheet" href="static/safe/css/main.css" /></head><body>'
        "<script>var safeid='dnKkVkwkzZfQKzEs';</script>"
        '<script src="static/safe/js/mainv2.js?v=20240518"></script>'
        "<script>(function(){var a=document.createElement('script');"
        "a.src='/cdn-cgi/challenge-platform/scripts/jsd/main.js';"
        "document.getElementsByTagName('head')[0].appendChild(a);})();</script>"
        "</body></html>"
    )
    snapshot = PageSnapshot(
        ok=False,
        url=request.url,
        final_url=request.url,
        mode="http",
        status=200,
        html=html,
        text=html,
        title="泰戈尔",
        metadata={
            "selector_found": False,
            "selector_wait_attempted": False,
        },
        errors=[],
    )

    assert detector.classify(snapshot, request) == "challenge"


def test_detector_does_not_treat_t66y_login_wall_with_conttpc_shell_as_success() -> None:
    detector = Detector()
    request = PageRequest(
        source="t66y",
        url="https://t66y.com/htm_data/2605/26/7261777.html",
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
            "<html><head><title>測試帖子 - 草榴社區 - t66y.com</title></head>"
            "<body><div class='tpc_content do_not_catch' id='conttpc'>"
            "請先登錄後繼續訪問，您必須登錄後才可查看完整內容"
            "</div></body></html>"
        ),
        text="請先登錄後繼續訪問，您必須登錄後才可查看完整內容",
        title="測試帖子 - 草榴社區 - t66y.com",
        metadata={},
        errors=[],
    )

    assert detector.classify(snapshot, request) == "login"


def test_assess_sehuatang_list_page_does_not_treat_login_wall_with_mobile_link_as_success() -> None:
    html = "<html><body><div>請先登錄後繼續訪問，您必須登錄</div><a href='forum.php?mod=viewthread&tid=2001&mobile=2'>返回主題</a></body></html>"

    assessment = assess_sehuatang_list_page(html)

    assert assessment.success is False
    assert assessment.blocker == "login_wall"


def test_detector_does_not_treat_sehuatang_login_wall_with_mobile_link_as_success() -> None:
    detector = Detector()
    request = PageRequest(
        source="sehuatang",
        url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        purpose="list",
        wait_selector="tbody[id^='normalthread_']",
    )
    html = (
        "<html><head><title>色花堂 - 手机版列表</title></head><body>"
        "<div>請先登錄後繼續訪問，您必須登錄</div>"
        "<a href='forum.php?mod=viewthread&tid=2001&mobile=2'>返回主題</a>"
        "</body></html>"
    )
    snapshot = PageSnapshot(
        ok=False,
        url=request.url,
        final_url=request.url,
        mode="http",
        status=200,
        html=html,
        text="請先登錄後繼續訪問 您必須登錄 返回主題",
        title="色花堂 - 手机版列表",
        metadata={},
        errors=[],
    )

    assert detector.classify(snapshot, request) == "login"
