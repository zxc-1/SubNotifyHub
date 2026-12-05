import pytest

from notifier.mediahelp import MediaHelpNotifyPayload, build_mediahelp_notification


@pytest.mark.parametrize(
    "event",
    [
        "mediahelp_login_success",
        "mediahelp_login_failed",
        "mediahelp_not_authenticated",
        "mediahelp_sub_created",
        "mediahelp_sub_updated_seasons",
        "mediahelp_sub_deleted",
        "mediahelp_sub_already",
        "mediahelp_sub_create_failed",
        "mediahelp_sub_update_failed",
        "mediahelp_sub_delete_failed",
        "forward_subscribe_failed",
        "forward_unsubscribe_failed",
    ],
)
def test_rex_messages_render_actual_source_and_recovery_entry(event):
    content = build_mediahelp_notification(
        MediaHelpNotifyPayload(
            event=event,
            data={
                "source_tag": "Rex 客户端",
                "login_via": "rex",
                "title": "Audit Show",
                "tmdb_id": 1399,
                "season": 1,
                "media_type": "tv",
                "detail": "synthetic failure",
                "reason": "synthetic failure",
            },
        )
    )
    assert content is not None
    message = content.text.replace("\u200b", "")
    assert message.startswith("🛰️ 来源：Rex 客户端\n")
    assert "Forward" not in message
    assert "未知 MediaHelp 事件" not in message


@pytest.mark.parametrize(
    "source,expected",
    [
        (None, "Forward 客户端"),
        ("Forward 客户端", "Forward 客户端"),
        ("热榜订阅", "热榜订阅"),
        ("分享链接", "分享链接"),
        ("Web UI", "Web UI"),
        ("Web UI（TG Bot 页面）", "Web UI（TG Bot 页面）"),
    ],
)
def test_existing_notification_sources_keep_their_identity(source, expected):
    content = build_mediahelp_notification(MediaHelpNotifyPayload(event="mediahelp_sub_created", data={"source_tag": source, "title": "Audit"}))
    assert content is not None
    assert content.text.replace("\u200b", "").splitlines()[0].endswith(f"来源：{expected}")


def test_webui_login_notification_does_not_assume_tgbot_page():
    content = build_mediahelp_notification(MediaHelpNotifyPayload(event="mediahelp_login_success", data={"source_tag": "Web UI", "login_via": "webui"}))
    assert content is not None
    assert "TG Bot 页面" not in content.text
    assert "登录位置：🌐 Web UI" in content.text


def _login_failed_text(data: dict) -> str:
    content = build_mediahelp_notification(MediaHelpNotifyPayload(event="mediahelp_login_failed", data={"username": "admin", **data}))
    assert content is not None
    return content.text.replace("\u200b", "")


def test_login_failed_notice_reports_failures_merged_since_last_notice():
    assert "上次通知后又失败了 3 次" in _login_failed_text({"suppressed_failures": 3})


@pytest.mark.parametrize("value", [None, 0, -1, True])
def test_login_failed_notice_omits_merged_count_without_a_positive_number(value):
    assert "上次通知后又失败了" not in _login_failed_text({"suppressed_failures": value})
