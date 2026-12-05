"""Receipts for one delivery attempt to a frozen notification destination."""

from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True, slots=True)
class NotificationContent:
    event_id: str
    title: str
    text: str


@dataclass(frozen=True, slots=True)
class DeliveryChannel:
    channel: str
    destination: str
    credential_revision: str
    parse_mode: str | None = None
    skipped: bool = False


@dataclass(frozen=True, slots=True)
class DeliveryPart:
    part_id: str
    channel: str
    destination: str
    credential_revision: str
    text: str
    parse_mode: str | None
    skipped: bool = False


@dataclass(frozen=True, slots=True)
class DeliveryPlan:
    event_id: str
    content_digest: str
    parts: tuple[DeliveryPart, ...]


@dataclass(frozen=True, slots=True)
class ChannelReceipt:
    part_id: str
    state: Literal["sent", "rejected_before_send", "unknown", "skipped"]
    message_id: str | None = None
    code: str | None = None
    retryable: bool = False
    retry_after: float | None = None
    http_status: int | None = None


class NotificationDeliveryPort(Protocol):
    def snapshot(self) -> tuple[DeliveryChannel, ...]: ...
    def prepare(self, content: NotificationContent, channel_snapshot: tuple[DeliveryChannel, ...]) -> DeliveryPlan: ...
    async def send_part(self, part: DeliveryPart) -> ChannelReceipt: ...
