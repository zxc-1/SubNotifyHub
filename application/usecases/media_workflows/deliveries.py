"""Idempotent retries and operator-confirmed resends for the current library's trackable deliveries."""

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.models import CommandContext
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.outbox import OutboxStore


class DeliveryCommands:
    def __init__(self, outbox: OutboxStore, requests: IdempotencyStore):
        self.outbox = outbox
        self.requests = requests

    async def retry(self, context: CommandContext, key: str, event_id: str, revision: int) -> tuple[int, dict]:
        return await self._requeue(context, "delivery.retry", self.outbox.retry_in, key, event_id, revision)

    async def resend(self, context: CommandContext, key: str, event_id: str, revision: int) -> tuple[int, dict]:
        return await self._requeue(context, "delivery.resend", self.outbox.resend_in, key, event_id, revision)

    async def _requeue(self, context: CommandContext, operation: str, requeue_in, key: str, event_id: str, revision: int) -> tuple[int, dict]:
        async def command(tx):
            result = await requeue_in(tx, event_id, LIBRARY_OWNER, revision)
            return 202, {field: result[field] for field in ("event_id", "revision", "state")}

        return await self.requests.execute(
            context.actor_key,
            operation,
            key,
            {"event_id": event_id, "expected_revision": revision},
            command,
        )
