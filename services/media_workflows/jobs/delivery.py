"""Perform one fenced outbox send without replaying an unacknowledged request."""

import asyncio
from collections.abc import Awaitable, Callable
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from ports.notification_delivery import ChannelReceipt, DeliveryPart
from services.media_workflows.stores.outbox import OutboxStore, notification_retry_allowed

__all__ = ["OutboxDispatcher", "notification_retry_allowed"]


class OutboxDispatcher:
    def __init__(self, store: OutboxStore, send_part: Callable[[DeliveryPart], Awaitable[ChannelReceipt]], *, lease_ms: int = 60_000):
        self.store = store
        self.send_part = send_part
        self.worker = uuid4().hex
        self.lease_ms = lease_ms

    async def run_once(self, now_ms: int) -> int:
        claim = await self.store.claim(now_ms, self.worker, lease_ms=self.lease_ms)
        if claim is None:
            return 0
        try:
            async with asyncio.timeout(self.lease_ms / 1000):
                receipt = await self.send_part(claim.part)
        except Exception:
            receipt = ChannelReceipt(claim.part.part_id, "unknown", code="DELIVERY_OUTCOME_UNKNOWN")
        try:
            await self.store.record(claim, receipt, self.store.clock())
        except MediaWorkflowError as exc:
            if exc.code != "LEASE_LOST":
                raise
        return 1
