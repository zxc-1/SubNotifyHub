from domain.media_workflows.delivery import DeliveryEvent
from services.media_workflows.delivery_format import format_media_delivery


def test_failure_notification_is_explicit_and_redacts_private_fields():
    content = format_media_delivery(
        DeliveryEvent(
            "event",
            1,
            "notify",
            "library:default",
            "job",
            "subscription",
            {
                "kind": "media.subscription.failed",
                "title": "Show https://private.test/link",
                "counts": {"failed": 1},
                "error_code": "UPSTREAM_ERROR",
                "debug": "secret=synthetic",
            },
        )
    )
    assert content.title == "订阅失败 · Show [已隐藏]"
    assert "失败 1" in content.text
    assert "private.test" not in str(content) and "synthetic" not in str(content)
