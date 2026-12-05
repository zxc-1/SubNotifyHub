"""Project the existing subscription use case into the compatibility port."""

from dataclasses import asdict, is_dataclass
from itertools import product

from application.usecases.media_workflows.subscriptions import require_subscription_scope
from application.usecases.subscription_entrypoints import entry_context, normalize_legacy_policy, uses_legacy_telegram
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, MediaActor


class NativeSubscriptionBackend:
    def __init__(self, runtime) -> None:
        self._runtime = runtime

    @property
    def backend_instance_id(self) -> str:
        self._runtime.require_ready()
        identity = self._runtime.backend_instance_id
        if not identity:
            raise MediaWorkflowError("MEDIA_RUNTIME_UNAVAILABLE", "原生订阅后端身份不可用")
        return identity

    @property
    def ready(self) -> bool:
        return bool(self._runtime.ready and getattr(self._runtime, "subscription_commands", None))

    @property
    def bot_organization(self):
        self._runtime.require_ready()
        return self._runtime.bot_organization

    @property
    def manual_resources(self):
        self._runtime.require_ready()
        return self._runtime.manual_resources

    @property
    def _commands(self):
        self._runtime.require_ready()
        commands = getattr(self._runtime, "subscription_commands", None)
        if commands is None:
            raise MediaWorkflowError("MEDIA_RUNTIME_UNAVAILABLE", "原生订阅用例尚未初始化")
        return commands

    def _context(self, actor: MediaActor, context: CommandContext | None) -> CommandContext:
        if context is not None:
            return context
        origin = actor.key.partition(":")[0]
        if origin == "admin":
            origin = "admin_api"
        return entry_context(actor, origin, self.backend_instance_id)

    async def capabilities(self) -> dict:
        self._runtime.require_ready()
        return await self._runtime.capabilities()

    async def recognize_share(self, actor: MediaActor, url: str, **hints) -> dict:
        from application.usecases.media_workflows.share_recognition import recognize_share

        self._runtime.require_ready()
        return await recognize_share(self._runtime, actor, url, **hints)

    async def default_target(self) -> dict:
        self._runtime.require_ready()
        directory = await self._runtime.library_commands.subscription_directory()
        return {"binding_id": directory["binding_id"], "root_id": directory["root_id"]}

    async def directory_defaults(self, actor: MediaActor) -> dict:
        require_subscription_scope(actor)
        self._runtime.require_ready()
        return await self._runtime.library_commands.subscription_directory(for_picker=True)

    async def directory_page(self, actor: MediaActor, binding_id: str, parent_id: str, cursor: str | None = None, limit: int = 20) -> dict:
        require_subscription_scope(actor)
        self._runtime.require_ready()
        await self._runtime.library.verified_default_binding(binding_id)
        return await self._runtime.library_commands.directories(binding_id, parent_id, cursor, limit, include_files=False)

    async def set_default_directory(self, actor: MediaActor, binding_id: str, root_id: str, revision: int, key: str) -> dict:
        require_subscription_scope(actor)
        self._runtime.require_ready()
        return await self._runtime.library_commands.set_subscription_directory(self._context(actor, None), binding_id, root_id, revision, key)

    async def _compatibility_policy(self, policy: dict) -> tuple[dict, list[dict]]:
        keywords, sources = policy.get("search_keywords"), policy.get("search_sources")
        if keywords is None and sources is None:
            return policy, []
        capabilities = {}
        if uses_legacy_telegram(policy):
            capabilities = (await self.capabilities()).get("search_sources", {})
        return normalize_legacy_policy(
            policy,
            tg_public=bool(capabilities.get("tg_public", {}).get("available")),
            tg_private=bool(capabilities.get("tg_private", {}).get("available")),
        )

    async def _prepare(self, payload: dict, *, select_seasons: bool = True) -> tuple[dict, list[dict]]:
        body = dict(payload)
        if not select_seasons and body.get("media_type") == "tv":
            body["selection"] = {"mode": "all"}
        warnings = []
        if "policy" in body and isinstance(body["policy"], dict):
            body["policy"], warnings = await self._compatibility_policy(body["policy"])
        if not body.get("target"):
            body["target"] = await self.default_target()
        if isinstance(body.get("schedule", {}), dict):
            body["schedule"] = {"enabled": True, **body.get("schedule", {})}
        policy = body.get("policy", {})
        if isinstance(policy, dict) and policy.get("generate_strm") is not False:
            profile_id = body.get("strm_profile_id")
            if profile_id is None:
                profile_id, warning = await self._subscription_profile(body["target"])
                if warning:
                    warnings.append(warning)
            if profile_id is not None:
                body["strm_profile_id"] = profile_id
                body["policy"] = {**policy, "generate_strm": True}
        return body, warnings

    async def _subscription_profile(self, target: dict) -> tuple[str | None, dict | None]:
        profiles = await self._commands.db.fetchall(
            "SELECT profile_id,cloud_root_id FROM mw_strm_profiles WHERE binding_id=? AND enabled=1 AND archived_at_ms IS NULL",
            (target["binding_id"],),
        )
        parent, visited = target["root_id"], set()
        while profiles and parent not in visited:
            visited.add(parent)
            matching = [row["profile_id"] for row in profiles if row["cloud_root_id"] == parent]
            if len(matching) == 1:
                return matching[0], None
            if len(matching) > 1:
                return None, {"code": "STRM_MAPPING_AMBIGUOUS", "message": "目标目录存在多个 STRM 映射，请为订阅选择映射"}
            if parent == "0":
                break
            entry = await self._commands.drive.stat(target["binding_id"], parent)
            if (entry.binding_id, entry.file_id, entry.is_dir) != (target["binding_id"], parent, True) or len(visited) >= 128:
                raise MediaWorkflowError("VALIDATION_ERROR", "订阅目标目录的父级无法核验")
            parent = entry.parent_id
        return None, {"code": "STRM_MAPPING_NOT_FOUND", "message": "目标目录没有启用的 STRM 映射，订阅暂不生成 STRM"}

    @staticmethod
    def _historical_inputs(payload: dict, receipt: dict):
        # Older receipts signed the resolved target and expanded Telegram aliases.
        # Each candidate must still match the original request HMAC.
        if "compatibility_warnings" in receipt:
            return
        body = dict(payload)
        if not body.get("target"):
            body["target"] = receipt["subscription"]["target"]
        policy = body.get("policy")
        if not isinstance(policy, dict):
            yield body
            return
        readiness = product((False, True), repeat=2) if uses_legacy_telegram(policy) else [(False, False)]
        for public, private in readiness:
            try:
                historical, _ = normalize_legacy_policy(policy, tg_public=public, tg_private=private)
            except MediaWorkflowError:
                return
            yield {**body, "policy": historical}

    async def ensure(
        self,
        actor: MediaActor,
        payload: dict,
        key: str,
        *,
        context: CommandContext | None = None,
        select_seasons: bool = True,
    ) -> dict:
        result = await self._commands.ensure(
            actor,
            payload,
            key,
            context=self._context(actor, context),
            prepare=lambda body: self._prepare(body, select_seasons=select_seasons),
            previous_inputs=lambda receipt: self._historical_inputs(payload, receipt),
            merge_existing_selection=select_seasons,
        )
        view = result["subscription"]
        return {
            "subscription_id": view["subscription_id"],
            "created": bool(result.get("created")),
            "changed": bool(result.get("changed")),
            "job_receipt": result.get("initial_job"),
            "backend_instance_id": self.backend_instance_id,
            "subscription": view,
            "warnings": result.get("compatibility_warnings", []),
        }

    async def list(self, actor: MediaActor, **filters) -> dict:
        return await self._commands.list(actor, **filters)

    async def _subscription_id(self, actor: MediaActor, identifier: str) -> str:
        return await self._commands.store.compatibility_id(identifier, require_subscription_scope(actor))

    async def get(self, actor: MediaActor, subscription_id: str) -> dict:
        return await self._commands.get(actor, await self._subscription_id(actor, subscription_id))

    async def update_selection(self, actor: MediaActor, subscription_id: str, revision: int, selection: dict, key: str, *, context=None) -> dict:
        subscription_id = await self._subscription_id(actor, subscription_id)
        return await self._commands.update(actor, subscription_id, revision, {"selection": selection}, key, context=self._context(actor, context))

    async def run(self, actor: MediaActor, subscription_id: str, revision: int, key: str, *, context=None) -> dict:
        subscription_id = await self._subscription_id(actor, subscription_id)
        receipt = await self._commands.run(actor, subscription_id, revision, key, context=self._context(actor, context))
        return asdict(receipt) if is_dataclass(receipt) else receipt

    async def batch_run(self, actor: MediaActor, key: str, *, context=None) -> dict:
        receipt = await self._commands.batch_run(actor, key, context=self._context(actor, context))
        return asdict(receipt) if is_dataclass(receipt) else receipt

    async def pause(self, actor: MediaActor, subscription_id: str, revision: int, key: str, *, context=None) -> dict:
        subscription_id = await self._subscription_id(actor, subscription_id)
        return await self._commands.pause(actor, subscription_id, revision, key, context=self._context(actor, context))

    async def archive(self, actor: MediaActor, subscription_id: str, revision: int, key: str, *, context=None) -> dict:
        subscription_id = await self._subscription_id(actor, subscription_id)
        return await self._commands.archive(actor, subscription_id, revision, key, context=self._context(actor, context))

    async def add_source(self, actor: MediaActor, subscription_id: str, revision: int, url: str, password: str | None, key: str, *, context=None) -> dict:
        subscription_id = await self._subscription_id(actor, subscription_id)
        return await self._commands.add_source(actor, subscription_id, revision, url, password, key, context=self._context(actor, context))

    async def defaults(self, actor: MediaActor) -> dict:
        values = await self._commands.defaults(actor)
        policy, warnings = await self._compatibility_policy(values["policy"])
        return {**values, "policy": policy, "schedule": {**values.get("schedule", {}), "enabled": True}, "warnings": warnings}
