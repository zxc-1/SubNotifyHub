from types import SimpleNamespace

import pytest


@pytest.mark.asyncio
async def test_tracks_each_part_from_one_telegram_call_and_checks_target_changes():
    from notifier.tracked_delivery import TrackedDelivery
    from ports.notification_delivery import NotificationContent

    config = SimpleNamespace(NOTIFIER_TYPES="telegram", NOTIFIER_DRY_RUN=False, TG_BOT_TOKEN="fixture-token", TG_CHAT_ID="-42", TG_PARSE_MODE="HTML")
    calls = []

    async def call(method, **options):
        calls.append((method, options))
        return {"ok": True, "_status": 200, "result": {"message_id": 72}}

    sender = TrackedDelivery(lambda: config, call=call)
    plan = sender.prepare(NotificationContent("event", "订阅更新", "剧集已保存\n" * 1100), sender.snapshot())
    assert len(plan.parts) > 1 and "fixture-token" not in repr(plan)
    confirmed = await sender.send_part(plan.parts[0])
    assert confirmed.state == "sent" and confirmed.message_id == "72"
    method, opt = calls[0]
    assert method == "sendMessage" and opt["max_attempts"] == 1 and opt["parse_mode_fallback"] is False
    config.TG_CHAT_ID = "-43"
    refused = await sender.send_part(plan.parts[1])
    assert refused.state == "rejected_before_send" and not refused.retryable and len(calls) == 1


@pytest.mark.asyncio
async def test_unknown_responses_dry_run_and_unsupported_channels():
    from notifier.tracked_delivery import TrackedDelivery
    from ports.notification_delivery import NotificationContent

    settings = SimpleNamespace(NOTIFIER_TYPES="telegram,dummy,external", NOTIFIER_DRY_RUN=False, TG_BOT_TOKEN="token", TG_CHAT_ID="-42")

    async def no_ack(*a, **kw):
        return None

    sender = TrackedDelivery(lambda: settings, call=no_ack)
    value = NotificationContent("event", "订阅更新", "完成")
    plan = sender.prepare(value, sender.snapshot())
    assert [r.state for r in [await sender.send_part(p) for p in plan.parts]] == ["unknown", "skipped", "rejected_before_send"]
    settings.NOTIFIER_DRY_RUN = True
    plan = sender.prepare(value, sender.snapshot())
    for p in plan.parts:
        assert (await sender.send_part(p)).state == "skipped"


@pytest.mark.asyncio
async def test_a_send_that_never_reached_telegram_is_retryable_and_a_lost_reply_stays_unknown():
    from notifier.tracked_delivery import TrackedDelivery
    from ports.notification_delivery import NotificationContent

    config = SimpleNamespace(NOTIFIER_TYPES="telegram", NOTIFIER_DRY_RUN=False, TG_BOT_TOKEN="fixture-token", TG_CHAT_ID="-42")
    # tg_call_json 的发消息失败结果：_not_sent 是连接都没建起来，_delivery_unknown 是请求可能已经到了 Telegram
    replies = iter(
        [
            {"ok": False, "description": "ConnectError: refused", "_status": 0, "_not_sent": True},
            {"ok": False, "description": "ReadTimeout: timed out", "_status": 0, "_delivery_unknown": True},
            {"ok": False, "description": "Bad Gateway", "_status": 502, "_delivery_unknown": True},
        ]
    )

    async def call(method, **options):
        return next(replies)

    sender = TrackedDelivery(lambda: config, call=call)
    part = sender.prepare(NotificationContent("event", "订阅更新", "完成"), sender.snapshot()).parts[0]
    never_sent = await sender.send_part(part)
    assert (never_sent.state, never_sent.code, never_sent.retryable) == ("rejected_before_send", "TELEGRAM_NETWORK_UNAVAILABLE", True)
    for _ in range(2):
        lost = await sender.send_part(part)
        assert (lost.state, lost.code, lost.retryable) == ("unknown", "DELIVERY_OUTCOME_UNKNOWN", False)
