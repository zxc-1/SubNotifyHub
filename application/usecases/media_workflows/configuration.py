from application.usecases.media_workflows import LIBRARY_OWNER
from application.usecases.media_workflows.library import LibraryCommands
from application.usecases.subscription_entrypoints import normalize_legacy_policy, uses_legacy_telegram
from domain.media_workflows.models import CommandContext
from services.media_workflows.stores.config import ConfigStore, requested_subscription_directory
from services.media_workflows.stores.events import EventStore
from services.media_workflows.stores.idempotency import IdempotencyStore


class ConfigurationCommands:
    def __init__(self, config: ConfigStore, events: EventStore, requests: IdempotencyStore, *, library_commands: LibraryCommands, telegram_status_in=None):
        self.config = config
        self.events = events
        self.requests = requests
        self.library_commands = library_commands
        self.telegram_status_in = telegram_status_in

    async def _search_defaults(self, tx, revision: int, patch: dict) -> tuple[dict, list[dict]]:
        defaults = patch.get("subscription_defaults")
        if not isinstance(defaults, dict) or not {"search_sources", "search_keywords"} & defaults.keys():
            return patch, []
        public = private = False
        if uses_legacy_telegram(defaults):
            proposed = await self.config.proposed_in(tx, revision, {"search": patch.get("search", {})})
            search = proposed.search
            access = {channel.access for channel in search.tg.channels if channel.enabled}
            public = bool(search.tg.base_url and "public" in access)
            if "private" in access and self.telegram_status_in:
                private = (await self.telegram_status_in(tx, search.tg_private))["state"] == "ready"
        policy, warnings = normalize_legacy_policy(defaults, tg_public=public, tg_private=private)
        return {**patch, "subscription_defaults": policy}, warnings

    async def patch(self, context: CommandContext, key: str, expected_revision: int, patch: dict) -> tuple[int, dict]:
        request = {"expected_revision": expected_revision, "patch": patch}
        target = requested_subscription_directory(patch)
        if target:
            previous = await self.requests.replay(context.actor_key, "config.patch", key, request)
            if previous is not None:
                return previous
            await self.library_commands.verify_subscription_directory(target.binding_id, target.root_id)

        async def command(tx):
            if target:
                await self.library_commands.library.verified_default_binding(target.binding_id, tx=tx)
            normalized, warnings = await self._search_defaults(tx, expected_revision, patch)
            result = await self.config.update_in(tx, expected_revision, normalized, context.actor_key)
            if warnings:
                result["warnings"] = warnings
            await self.events.append_in(
                tx, "log.recorded", context=context, owner_key=LIBRARY_OWNER, payload={"message": "媒体工作流配置已更新", "revision": result["revision"]}
            )
            return 200, result

        return await self.requests.execute(context.actor_key, "config.patch", key, request, command)

    async def queue(self, context: CommandContext, key: str, expected_revision: int, *, paused: bool | None, scheduler_paused: bool | None) -> tuple[int, dict]:
        async def command(tx):
            result = await self.config.queue_in(tx, expected_revision, paused, scheduler_paused)
            await self.events.append_in(tx, "queue.updated", context=context, owner_key=LIBRARY_OWNER, payload=result)
            return 200, result

        body = {"expected_revision": expected_revision, "paused": paused, "scheduler_paused": scheduler_paused}
        return await self.requests.execute(context.actor_key, "queue.update", key, body, command)
