from dataclasses import asdict

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore


class JobCommands:
    def __init__(self, jobs: JobStore, requests: IdempotencyStore):
        self.jobs = jobs
        self.requests = requests

    async def cleanup_zombies(self, context, key, stale_minutes):
        async def command(tx):
            now = self.jobs.clock()
            items = await self.jobs.recover_expired_in(tx, now, stale_before_ms=now - stale_minutes * 60_000, owner_key=LIBRARY_OWNER)
            await self.jobs.events.append_in(
                tx, "log.recorded", context=context, owner_key=LIBRARY_OWNER, payload={"message": "已回收过期任务租约", "counts": {"recovered": len(items)}}
            )
            return 200, {"cleaned_count": len(items), "items": items, "has_more": len(items) == 100}

        return await self.requests.execute(context.actor_key, "jobs.cleanup-zombies", key, {"stale_minutes": stale_minutes}, command)

    async def update(self, context: CommandContext, key: str, action: str, job_id: str, body: dict) -> tuple[int, dict]:
        actions = {
            "cancel": self.jobs.cancel_in,
            "retry": self.jobs.retry_in,
            "resume": self.jobs.resume_in,
            "priority": self.jobs.reprioritize_in,
            "recheck": self.jobs.recheck_in,
            "mark_not_applied": self.jobs.mark_not_applied_in,
        }
        if action not in actions:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "未知的任务操作")

        async def command(tx):
            receipt = await actions[action](tx, job_id, **body, context=context, owner_key=LIBRARY_OWNER)
            return 200 if action == "priority" else 202, asdict(receipt)

        return await self.requests.execute(context.actor_key, f"jobs.{action}", key, {"job_id": job_id, **body}, command)
