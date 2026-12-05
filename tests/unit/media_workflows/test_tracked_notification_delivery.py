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
