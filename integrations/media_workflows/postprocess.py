"""Compose tracked notifications and explicit Emby refresh requests."""

from dataclasses import asdict
from hashlib import sha256

import httpx

from domain.media_workflows.delivery import DeliveryEvent, RefreshReceipt
from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.rate_limit import retry_after_at_ms
from ports.notification_delivery import ChannelReceipt, DeliveryPart, DeliveryPlan, NotificationDeliveryPort
from services.media_workflows.delivery_format import format_media_delivery
from services.media_workflows.stores.events import wall_time_ms


class EmbyRefreshAdapter:
    """Refresh the integration-configured Emby; the native settings never choose another target."""

    def __init__(self, settings, *, http=None):
        self.settings = settings
        self.http = http

    def _target(self):
        settings = self.settings()
        base = str(getattr(settings, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
        key = str(getattr(settings, "EMBY_API_KEY", "") or "").strip()
        return base, key, sha256(key.encode()).hexdigest() if key else ""

    def plan(self, event: DeliveryEvent) -> DeliveryPlan:
        base, _, revision = self._target()
        part = DeliveryPart(event.event_id + "/refresh", "emby", base, revision, "", None)
        return DeliveryPlan(event.event_id, sha256(str(asdict(part)).encode()).hexdigest(), (part,))

    async def plan_in(self, tx, event):
        return self.plan(event)

    async def send_part(self, part: DeliveryPart) -> ChannelReceipt:
        base, key, revision = self._target()
        if (base, revision) != (part.destination, part.credential_revision):
            return ChannelReceipt(part.part_id, "rejected_before_send", code="EMBY_TARGET_CHANGED")
        if not base or not key:
            return ChannelReceipt(part.part_id, "rejected_before_send", code="EMBY_UNCONFIGURED")
        from core.http import get_http_client

        client = self.http or await get_http_client()
        try:
            response = await client.post(base + "/Library/Refresh", headers={"X-Emby-Token": key}, follow_redirects=False, timeout=20)
            try:
                if response.status_code in {200, 202, 204}:
                    return ChannelReceipt(part.part_id, "sent", code="EMBY_REFRESH_REQUESTED", http_status=response.status_code)
                if response.status_code == 429:
                    now = wall_time_ms()
                    deadline = retry_after_at_ms(response, now)
                    return ChannelReceipt(
                        part.part_id,
                        "rejected_before_send",
                        code="EMBY_RATE_LIMITED",
                        retryable=True,
                        retry_after=(deadline - now) / 1000 if deadline is not None else None,
                        http_status=response.status_code,
                    )
                if response.is_client_error and response.status_code != 408:
                    return ChannelReceipt(part.part_id, "rejected_before_send", code="EMBY_REFRESH_REJECTED", http_status=response.status_code)
                return ChannelReceipt(part.part_id, "unknown", code="EMBY_REFRESH_OUTCOME_UNKNOWN", http_status=response.status_code)
            finally:
                await response.aclose()
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            return ChannelReceipt(part.part_id, "rejected_before_send", code="EMBY_UNREACHABLE", retryable=True)
        except httpx.HTTPError:
            return ChannelReceipt(part.part_id, "unknown", code="EMBY_REFRESH_OUTCOME_UNKNOWN")

    async def refresh_library(self, event: DeliveryEvent) -> RefreshReceipt:
        receipt = await self.send_part(self.plan(event).parts[0])
        return RefreshReceipt({"sent": "requested", "unknown": "unknown"}.get(receipt.state, "failed"), receipt.code, receipt.retryable)


class NativeNotificationAdapter:
    def __init__(self, notifier: NotificationDeliveryPort, refresh: EmbyRefreshAdapter):
        self.notifier = notifier
        self.refresh = refresh

    def prepare(self, event: DeliveryEvent) -> DeliveryPlan:
        if event.kind == "emby.refresh":
            return self.refresh.plan(event)
        if event.kind != "notify":
            raise ValueError("Unknown postprocessing event")
        if event.payload.get("kind") == "media.bot_organization":
            from services.media_workflows.bot_organization_notifications import prepare_bot_notification

            return prepare_bot_notification(event, self.notifier)
        channels = self.notifier.snapshot()
        if event.payload.get("kind") == "media.notification.test" and event.payload.get("channel") != "all":
            channels = tuple(
                channel for channel in channels if channel.channel == event.payload.get("channel") or channel.channel == "dummy" and channel.skipped
            )
            if not channels:
                raise MediaWorkflowError("NOTIFICATION_UNCONFIGURED", "请求的通知渠道未启用")
        return self.notifier.prepare(format_media_delivery(event), channels)

    async def prepare_in(self, tx, event: DeliveryEvent) -> DeliveryPlan:
        if event.kind == "emby.refresh":
            return await self.refresh.plan_in(tx, event)
        return self.prepare(event)

    async def send_part(self, part: DeliveryPart) -> ChannelReceipt:
        if part.channel == "emby":
            return await self.refresh.send_part(part)
        return await self.notifier.send_part(part)
