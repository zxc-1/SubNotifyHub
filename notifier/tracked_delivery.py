"""Native outbox transport. Every Telegram part consumes one API attempt."""

from collections.abc import Awaitable, Callable
from hashlib import sha256
from html import escape

from core.telegram_errors import tg_extract_retry_after, tg_not_sent
from core.text_split import split_text
from notifier.mediahelp.anti_loop import break_forward_triggers
from notifier.notifier_factory import _parse_notifier_types
from ports.notification_delivery import ChannelReceipt, DeliveryChannel, DeliveryPart, DeliveryPlan, NotificationContent


class TrackedDelivery:
    def __init__(self, settings: Callable, *, call: Callable[..., Awaitable[dict | None]] | None = None):
        """``call`` is the Telegram Bot API transport; the composition root wires the real one."""
        self.settings = settings
        self.call = call

    def snapshot(self) -> tuple[DeliveryChannel, ...]:
        config = self.settings()
        if getattr(config, "NOTIFIER_DRY_RUN", False):
            return (DeliveryChannel("dummy", "", "", skipped=True),)
        channels = []
        for kind in _parse_notifier_types(config) or ["telegram"]:
            if kind == "telegram":
                destination = str(getattr(config, "TG_CHAT_ID", "") or "").strip()
                token = str(getattr(config, "TG_BOT_TOKEN", "") or "").strip()
                revision = sha256(token.encode()).hexdigest() if token else ""
                mode = "HTML" if str(getattr(config, "TG_PARSE_MODE", "")).upper() == "HTML" else None
                channels.append(DeliveryChannel(kind, destination, revision, mode))
            else:
                channels.append(DeliveryChannel(kind, "", "", skipped=kind == "dummy"))
        return tuple(channels)

    def prepare(self, content: NotificationContent, channel_snapshot: tuple[DeliveryChannel, ...]) -> DeliveryPlan:
        text = break_forward_triggers("\n".join(filter(None, (content.title, content.text))))
        digest = sha256(text.encode()).hexdigest()
        parts = []
        for channel in channel_snapshot:
            # Split plain text before escaping to keep HTML entities within one part. The
            # conservative HTML bound accommodates up to six bytes per escaped character.
            chunks = split_text(text, limit=640 if channel.parse_mode else 1950) if channel.channel in {"telegram", "telegram_reply"} else [""]
            for index, chunk in enumerate(chunks or [""]):
                value = escape(chunk) if channel.parse_mode else chunk
                key = sha256(f"{content.event_id}/{channel.channel}/{index}/{digest}".encode()).hexdigest()
                parts.append(DeliveryPart(key, channel.channel, channel.destination, channel.credential_revision, value, channel.parse_mode, channel.skipped))
        return DeliveryPlan(content.event_id, digest, tuple(parts))

    def reply_channel(self, chat_id: int) -> DeliveryChannel:
        if type(chat_id) is not int or not chat_id:
            raise ValueError("expected an admitted Telegram chat ID")
        config = self.settings()
        token = str(getattr(config, "TG_BOT_TOKEN", "") or "").strip()
        return DeliveryChannel(
            "telegram_reply", str(chat_id), sha256(token.encode()).hexdigest() if token else "", skipped=bool(getattr(config, "NOTIFIER_DRY_RUN", False))
        )

    def _unsendable(self, part: DeliveryPart) -> ChannelReceipt | None:
        """Receipt for a part that must not reach its recorded target any more; None when the target still matches."""
        if part.skipped:
            return ChannelReceipt(part.part_id, "skipped", code="NOTIFICATION_DRY_RUN")
        if part.channel not in {"telegram", "telegram_reply"}:
            return ChannelReceipt(part.part_id, "rejected_before_send", code="NOTIFICATION_RECEIPT_UNSUPPORTED")
        if part.channel == "telegram_reply":
            current = self.reply_channel(int(part.destination))
            if current.skipped:
                return ChannelReceipt(part.part_id, "skipped", code="NOTIFICATION_DRY_RUN")
        else:
            current = next((c for c in self.snapshot() if c.channel == "telegram"), None)
        if current is None or (current.destination, current.credential_revision) != (part.destination, part.credential_revision):
            return ChannelReceipt(part.part_id, "rejected_before_send", code="NOTIFICATION_TARGET_CHANGED")
        if not current.destination or not current.credential_revision:
            return ChannelReceipt(part.part_id, "rejected_before_send", code="NOTIFICATION_UNCONFIGURED")
        return None

    async def send_part(self, part: DeliveryPart) -> ChannelReceipt:
        if (receipt := self._unsendable(part)) is not None:
            return receipt
        token = str(getattr(self.settings(), "TG_BOT_TOKEN", "") or "").strip()
        if sha256(token.encode()).hexdigest() != part.credential_revision:
            return ChannelReceipt(part.part_id, "rejected_before_send", code="NOTIFICATION_TARGET_CHANGED")
        payload = {"chat_id": part.destination, "text": part.text, "disable_web_page_preview": True}
        if part.parse_mode:
            payload["parse_mode"] = part.parse_mode
        if self.call is None:
            raise RuntimeError("TrackedDelivery needs a Telegram transport before it can send")
        response = await self.call("sendMessage", token=token, json_payload=payload, max_attempts=1, parse_mode_fallback=False, log_ctx="native_media:notify")
        return _sent_receipt(part, response)


def _sent_receipt(part: DeliveryPart, response: dict | None) -> ChannelReceipt:
    if not isinstance(response, dict):
        return ChannelReceipt(part.part_id, "unknown", code="DELIVERY_OUTCOME_UNKNOWN")
    message = response.get("result")
    if response.get("ok") is True and isinstance(message, dict) and type(message.get("message_id")) is int and message["message_id"] > 0:
        return ChannelReceipt(part.part_id, "sent", message_id=str(message["message_id"]))
    if tg_not_sent(response):
        # The request never reached Telegram, so sending it again cannot duplicate the message.
        return ChannelReceipt(part.part_id, "rejected_before_send", code="TELEGRAM_NETWORK_UNAVAILABLE", retryable=True)
    status = response.get("error_code")
    if response.get("ok") is False and type(status) is int and 400 <= status < 500:
        return ChannelReceipt(
            part.part_id, "rejected_before_send", code=f"TELEGRAM_{status}", retryable=status == 429, retry_after=tg_extract_retry_after(response)
        )
    return ChannelReceipt(part.part_id, "unknown", code="DELIVERY_OUTCOME_UNKNOWN")
