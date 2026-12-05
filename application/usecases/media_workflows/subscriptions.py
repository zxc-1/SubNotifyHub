"""Authenticated subscription definitions and immutable run acceptance."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from copy import deepcopy
from dataclasses import asdict, dataclass
from functools import partial
from typing import TYPE_CHECKING, Annotated, Literal
from uuid import uuid4

from pydantic import Field, PositiveInt, StringConstraints, ValidationError, field_validator

from application.usecases.media_workflows import LIBRARY_OWNER
from application.usecases.media_workflows.subscription_sources import (
    _allow_manual_source,
    _DuplicateSource,
    _manual_source,
    _new_source,
    _public_source,
    _rechecked_source,
    _SourceEdit,
)
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand, JobReceipt, MediaActor
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.acquisition.operations import require_free_space
from services.media_workflows.config import (
    ConfigSection,
    FileFilter,
    MediaConfig,
    PostprocessConfig,
    SearchKeywords,
    SpaceGuard,
    SubscriptionQuality,
    SubscriptionTarget,
    ValidationBudgetOverride,
)
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.jobs.registry import JobExecution, JobOutcome, JobRegistry
from services.media_workflows.search.normalizer import classify_resource
from services.media_workflows.search.policy import plan_sources
from services.media_workflows.stores.events import clean_event_text
from services.media_workflows.stores.idempotency import CommandHandler, IdempotencyStore, PreviousInputs
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.outbox import OutboxStore
from services.media_workflows.stores.schedules import CronSchedule, ScheduleStore
from services.media_workflows.stores.secrets import SecretsStore
from services.media_workflows.stores.strm import StrmProfile, StrmStore
from services.media_workflows.stores.subscriptions import SubscriptionStore
from services.media_workflows.subscriptions.selection import merge_selection, normalize_selection

if TYPE_CHECKING:
    from services.media_workflows.jobs.scheduler import ScheduleOccurrence

_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
_HasHandler = Callable[[str], bool]
_HasSource = Callable[[str], bool]
SourceSnapshotIn = Callable[[SqlTransaction, MediaConfig], Awaitable[dict]]
PrepareSubscription = Callable[[dict], Awaitable[tuple[dict, list[dict]]]]


class SubscriptionSchedule(ConfigSection):
    enabled: bool = False
    cron: str = "0 */6 * * *"
    timezone: str = "Asia/Shanghai"


class SubscriptionPolicy(ConfigSection):
    inherit_defaults: list[str] = Field(default_factory=list)
    quality: SubscriptionQuality | None = Field(default_factory=SubscriptionQuality)
    file_filter: FileFilter | None = Field(default_factory=FileFilter)
    space_guard: SpaceGuard | None = Field(default_factory=SpaceGuard)
    enable_rapid: bool = False
    source_providers: list[_Text] | None = None
    search_sources: list[_Text] | None = None
    search_keywords: SearchKeywords = Field(default_factory=list)
    validation_budget: ValidationBudgetOverride | None = None
    organize: bool | None = Field(default=None, description="null follows the TMDB directory rules for this media type at run acceptance")
    generate_strm: bool = False
    continue_ongoing: bool = True
    pause_when_complete: bool = True
    postprocess: PostprocessConfig = Field(default_factory=PostprocessConfig)
    task_timeout_seconds: PositiveInt | None = None

    @field_validator("inherit_defaults")
    @classmethod
    def known_inheritance_paths(cls, value):
        if any(path not in _INHERITABLE_POLICY_FIELDS for path in value) or len(set(value)) != len(value):
            raise ValueError("unknown or duplicate inherited policy field")
        return value

    @field_validator("search_sources")
    @classmethod
    def normalize_search_sources(cls, value: list[str] | None) -> list[str] | None:
        return ["re0" if item == "hdhive" else item for item in value] if value is not None else None


class SubscriptionTargetInput(ConfigSection):
    binding_id: _Text
    root_id: _Text | None = None


class SubscriptionCreate(ConfigSection):
    media_type: Literal["movie", "tv"]
    tmdb_id: PositiveInt
    title: _Text
    display_name: _Text | None = None
    target: SubscriptionTargetInput | None = None
    variant: _Text = "default"
    selection: dict = Field(default_factory=dict)
    policy: SubscriptionPolicy = Field(default_factory=SubscriptionPolicy)
    schedule: SubscriptionSchedule = Field(default_factory=SubscriptionSchedule)
    lifecycle: Literal["active", "paused"] = "active"
    strm_profile_id: _Text | None = None
    run_immediately: bool = False


class SubscriptionInput(SubscriptionCreate):
    target: SubscriptionTarget


def require_subscription_scope(actor: MediaActor) -> str:
    if LIBRARY_OWNER not in actor.scopes:
        raise MediaWorkflowError("NOT_FOUND", "subscription scope was not found")
    return LIBRARY_OWNER


def _merge(base: dict, patch: dict) -> dict:
    return {**base, **{key: _merge(base[key], value) if isinstance(base.get(key), dict) and isinstance(value, dict) else value for key, value in patch.items()}}


async def _config(db: Db | SqlTransaction, revision: int | None = None) -> tuple[int, MediaConfig]:
    row = await db.fetchone(
        """SELECT revision,payload_json FROM mw_config_versions WHERE revision=coalesce(?,(
               SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1))""",
        (revision,),
    )
    return row["revision"], MediaConfig.model_validate_json(row["payload_json"])


def _saved_data(item: dict) -> dict:
    data = {key: item[key] for key in SubscriptionInput.model_fields if key in item}
    display_name = data.get("display_name")
    if item["created_origin"] == "import" and isinstance(display_name, str) and not display_name.strip():
        data["display_name"] = None
    return data


def _validate(data: dict) -> dict:
    try:
        result = SubscriptionInput.model_validate(data).model_dump(mode="json")
    except ValidationError as exc:
        fields = [{"loc": list(error["loc"]), "type": error["type"]} for error in exc.errors(include_input=False)]
        raise MediaWorkflowError("VALIDATION_ERROR", "invalid subscription definition", details={"fields": fields}) from None
    result["selection"] = normalize_selection(result["media_type"], result["selection"])
    CronSchedule(result["schedule"]["cron"], result["schedule"]["timezone"])
    return result


def _initial_policy(config: MediaConfig) -> dict:
    return (
        SubscriptionPolicy().model_dump(mode="json")
        | config.subscription_defaults.model_dump(mode="json", exclude={"target", "cleanup"})
        | {
            "postprocess": config.postprocess.model_dump(mode="json"),
        }
    )


_INHERITABLE_POLICY_FIELDS = (
    "quality",
    "file_filter.extensions",
    "file_filter.min_bytes",
    "file_filter.max_bytes",
    "space_guard.enabled",
    "space_guard.min_free_bytes",
    "enable_rapid",
    "source_providers",
    "search_sources",
    "search_keywords",
    "validation_budget.max_attempted",
    "validation_budget.max_valid_discovered",
    "validation_budget.interval_seconds",
    "postprocess.emby_refresh",
    "postprocess.notify",
)


def _copy_default(policy, defaults, path):
    group, _, field = path.partition(".")
    if field:
        default_group = defaults[group] or {}
        policy[group] = {**(policy.get(group) or {}), field: default_group.get(field)}
    else:
        policy[group] = deepcopy(defaults[group])


def _effective_policy(policy, config):
    result = deepcopy(policy)
    defaults = _initial_policy(config)
    for path in policy.get("inherit_defaults", ()):
        _copy_default(result, defaults, path)
    return result


def _definition_policy(config, supplied, previous=None):
    defaults = _initial_policy(config)
    result = deepcopy(previous if previous is not None else defaults)
    inherited = set(previous.get("inherit_defaults", ())) if previous is not None else set(_INHERITABLE_POLICY_FIELDS)
    supplied = supplied or {}
    for key, value in supplied.items():
        if key == "inherit_defaults":
            continue
        paths = [path for path in _INHERITABLE_POLICY_FIELDS if path == key or path.startswith(key + ".")]
        if value is None and paths:
            inherited.update(paths)
            continue
        if isinstance(value, dict) and any("." in path for path in paths):
            for field in value:
                inherited.discard(key + "." + field)
            result[key] = _merge(result.get(key) or {}, value)
        else:
            inherited.difference_update(paths)
            result[key] = _merge(result[key], value) if isinstance(result.get(key), dict) and isinstance(value, dict) else value
    if "inherit_defaults" in supplied:
        explicit = supplied["inherit_defaults"]
        if not isinstance(explicit, list) or any(path not in _INHERITABLE_POLICY_FIELDS for path in explicit):
            raise MediaWorkflowError("VALIDATION_ERROR", "invalid inherited policy fields")
        inherited = set(explicit)
    result["inherit_defaults"] = sorted(inherited)
    return _effective_policy(result, config)


@dataclass(frozen=True)
class _Creation:
    """A create/ensure command's inputs, fixed before the transaction that applies it."""

    actor: MediaActor
    owner: str
    context: CommandContext
    ensure: bool
    merge_existing_selection: bool
    revision: int
    config: MediaConfig
    data: dict
    warnings: list[dict] | None  # None unless a compatibility preparer ran


@dataclass(frozen=True)
class _Edit:
    """A subscription edit validated outside the transaction that applies it."""

    owner: str
    subscription_id: str
    revision: int
    patch: dict
    action: str
    context: CommandContext
    data: dict
    verify_target: bool


class SubscriptionUsecase:
    def __init__(
        self,
        db: Db,
        store: SubscriptionStore,
        jobs: JobStore,
        requests: IdempotencyStore,
        schedules: ScheduleStore,
        secrets: SecretsStore,
        drive: MediaDrivePort,
        *,
        outbox: OutboxStore,
        job_available: _HasHandler | None = None,
        source_available: _HasSource | None = None,
        source_snapshot_in: SourceSnapshotIn | None = None,
    ) -> None:
        self.db = db
        self.store = store
        self.jobs = jobs
        self.requests = requests
        self.schedules = schedules
        self.secrets = secrets
        self.drive = drive
        self.outbox = outbox
        self.job_available = job_available or (lambda _kind: False)
        self.source_available = source_available or (lambda source: source == "manual")
        self.source_snapshot_in = source_snapshot_in

    async def _context(self, actor: MediaActor, context: CommandContext | None) -> CommandContext:
        if context is not None:
            if context.actor_key != actor.key:
                raise MediaWorkflowError("NOT_FOUND", "subscription actor scope does not match")
            return context
        row = await self.db.fetchone("SELECT runtime_instance_id FROM mw_runtime_control WHERE singleton=1")
        return CommandContext(actor.key, "admin_api" if actor.is_admin else "system", uuid4().hex, uuid4().hex, "native:" + row[0])

    async def _replay(self, actor: MediaActor, action: str, key: str, request: dict, *, previous_inputs: PreviousInputs | None = None) -> dict | None:
        stored = await self.requests.replay(actor.key, action, key, request, previous_inputs=previous_inputs)
        return stored[1] if stored is not None else None

    async def _event(self, tx: SqlTransaction, context: CommandContext, item: dict, *, change: str | None = None) -> None:
        fields = {"state": item["lifecycle"], "revision": item["revision"]}
        if change:
            fields["kind"] = f"media.subscription.{change}"
        event = await self.jobs.events.append_in(
            tx,
            "subscription.updated",
            context=context,
            owner_key=item["owner_key"],
            subscription_id=item["subscription_id"],
            payload=fields,
            now_ms=self.jobs.clock(),
        )
        _, config = await _config(tx)
        if change and _effective_policy(item["policy"], config).get("postprocess", {}).get("notify"):
            await self.outbox.enqueue_in(
                tx,
                source_event_id=event["event_id"],
                owner_key=item["owner_key"],
                subscription_id=item["subscription_id"],
                kind="notify",
                payload={**fields, "provenance": "native_media", "title": clean_event_text(item.get("display_name") or item["title"])},
            )

    async def _schedule(self, tx: SqlTransaction, item_id: str, data: dict) -> None:
        schedule = data["schedule"]
        await self.schedules.upsert_in(
            tx,
            "subscription",
            item_id,
            schedule["cron"],
            schedule["timezone"],
            data["lifecycle"] == "active" and schedule["enabled"],
            now_ms=self.jobs.clock(),
        )

    async def _sources_in(self, tx: SqlTransaction, config: MediaConfig, binding_id: str) -> dict:
        snapshot = await self.source_snapshot_in(tx, config) if self.source_snapshot_in is not None else {}
        binding = await tx.fetchone("SELECT provider_id FROM mw_bindings WHERE binding_id=?", (binding_id,))
        return {**snapshot, "target_provider": binding["provider_id"] if binding else None}

    def _usable_sources(self, item: dict, config: MediaConfig, snapshot: dict) -> tuple[list[str], list[dict]]:
        policy = _effective_policy(item["policy"], config)
        override = policy["search_sources"]
        ordered = list(override) if override is not None else [source.id for source in config.search.sources]
        has_manual = any(
            entry.get("enabled", True) and _allow_manual_source(entry, policy, snapshot.get("target_provider", "pan115"))
            for entry in item.get("manual_sources", [])
        )
        if has_manual:
            ordered = ["manual", *(source for source in ordered if source != "manual")]
        plan = plan_sources(config.search, tuple(ordered))
        enabled, excluded = [], []
        for source in plan:
            reason = source.excluded_reason
            readiness = snapshot.get("readiness", {})
            if reason is None:
                reason = (
                    readiness[source.source_id]
                    if source.source_id in readiness
                    else (None if self.source_available(source.source_id) else "SEARCH_NOT_CONFIGURED")
                )
            if config.search.uses_telegram_account(source.source_id) and snapshot.get("telegram_generation") is None:
                reason = reason or "SEARCH_AUTH_REQUIRED"
            if source.source_id == "re0" and config.search.site_access_mode("re0") == "api" and snapshot.get("re0_generation") is None:
                reason = reason or "SEARCH_AUTH_REQUIRED"
            if reason is None and (
                source.source_id == "manual"
                and not any(
                    entry.get("enabled", True) and _allow_manual_source(entry, policy, snapshot.get("target_provider", "pan115"))
                    for entry in item.get("manual_sources", [])
                )
            ):
                reason = "SEARCH_NOT_CONFIGURED"
            if reason:
                excluded.append({"source_id": source.source_id, "reason": reason})
            else:
                enabled.append(source.source_id)
        return enabled, excluded

    async def _target(self, item: dict, *, root_check: bool, run_check: bool) -> None:
        target = item["target"]
        binding = await self.db.fetchone("SELECT state FROM mw_bindings WHERE binding_id=?", (target["binding_id"],))
        if binding is None:
            raise MediaWorkflowError("NOT_FOUND", "115 target binding was not found")
        if root_check or run_check:
            await self.drive.verify_binding(target["binding_id"])
        if root_check:
            root = await self.drive.stat(target["binding_id"], target["root_id"])
            if (root.binding_id, root.file_id, root.is_dir) != (target["binding_id"], target["root_id"], True):
                raise MediaWorkflowError("VALIDATION_ERROR", "subscription target must be a directory in the 115 binding")
        if run_check:
            _, config = await _config(self.db)
            await self.check_capacity({**item, "policy": _effective_policy(item["policy"], config)})

    async def check_capacity(self, item: dict) -> None:
        guard = item["policy"]["space_guard"]
        if guard["enabled"]:
            await require_free_space(self.drive, item["target"]["binding_id"], guard["min_free_bytes"])

    @staticmethod
    async def _require_verified_target(tx: SqlTransaction, binding_id: str) -> None:
        binding = await tx.fetchone("SELECT state FROM mw_bindings WHERE binding_id=?", (binding_id,))
        if binding is None or binding["state"] != "verified":
            code = "ACCOUNT_IDENTITY_CHANGED" if binding and binding["state"] in {"identity_changed", "retired"} else "CREDENTIAL_UNAVAILABLE"
            raise MediaWorkflowError(code, "订阅受理前 115 绑定已变化，请重新验证账号")

    async def _valid_profile(self, tx: SqlTransaction, item: dict) -> None:
        if not item["policy"]["generate_strm"]:
            return
        row = await tx.fetchone(
            "SELECT binding_id,enabled,archived_at_ms FROM mw_strm_profiles WHERE profile_id=?",
            (item["strm_profile_id"],),
        )
        if not row or row["binding_id"] != item["target"]["binding_id"] or row["archived_at_ms"] is not None:
            raise MediaWorkflowError("VALIDATION_ERROR", "subscription requires a STRM profile for its target binding")
        if item["lifecycle"] == "active" and not row["enabled"]:
            raise MediaWorkflowError("INVALID_STATE", "subscription STRM profile is disabled")

    def _check_active(self, item: dict, config: MediaConfig, snapshot: dict) -> None:
        enabled, _ = self._usable_sources(item, config, snapshot)
        if item["lifecycle"] == "active" and not enabled:
            raise MediaWorkflowError("SEARCH_NOT_CONFIGURED", "subscription has no effective search sources")

    def _require_handler(self, kind: str) -> None:
        if not self.job_available(kind):
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "this subscription action is unavailable")

    async def defaults(self, actor: MediaActor) -> dict:
        require_subscription_scope(actor)
        revision, config = await _config(self.db)
        target = config.subscription_defaults.target
        return {
            "revision": revision,
            "target": target.model_dump() if target else None,
            "policy": _initial_policy(config),
            "schedule": {"enabled": False, "cron": config.cron, "timezone": config.timezone},
            "cleanup": config.subscription_defaults.cleanup.model_dump(mode="json"),
            "organization": config.organization.model_dump(mode="json"),
        }

    async def get(self, actor: MediaActor, subscription_id: str) -> dict:
        owner = require_subscription_scope(actor)
        async with self.db.transaction() as tx:
            raw = await self.store.get(subscription_id, owner, tx=tx, private=True)
            item = {key: value for key, value in raw.items() if key not in {"manual_sources", "legacy_schedule_review"}}
            _, config = await _config(tx)
            snapshot = await self._sources_in(tx, config, raw["target"]["binding_id"])
        return self._with_sources(item, raw, config, snapshot)

    def _with_sources(self, item: dict, raw: dict, config: MediaConfig, snapshot: dict) -> dict:
        enabled, excluded = self._usable_sources(raw, config, snapshot)
        return {
            **item,
            "policy": _effective_policy(item["policy"], config),
            "effective_sources": enabled,
            "excluded_sources": excluded,
            "warnings": [] if enabled else ["SEARCH_NOT_CONFIGURED"],
        }

    async def list(self, actor: MediaActor, **filters) -> dict:
        result = await self.store.list(require_subscription_scope(actor), **filters)
        _, config = await _config(self.db)
        result["items"] = [{**item, "policy": _effective_policy(item["policy"], config)} for item in result["items"]]
        return result

    async def create(self, actor: MediaActor, payload: dict, request_key: str, *, context: CommandContext | None = None) -> dict:
        return await self._create(actor, payload, request_key, context=context, ensure=False)

    async def ensure(
        self,
        actor: MediaActor,
        payload: dict,
        request_key: str,
        *,
        context: CommandContext | None = None,
        prepare: PrepareSubscription | None = None,
        previous_inputs: PreviousInputs | None = None,
        merge_existing_selection: bool = True,
    ) -> dict:
        return await self._create(
            actor,
            payload,
            request_key,
            context=context,
            ensure=True,
            prepare=prepare,
            previous_inputs=previous_inputs,
            merge_existing_selection=merge_existing_selection,
        )

    async def _create(
        self,
        actor: MediaActor,
        payload: dict,
        key: str,
        *,
        context: CommandContext | None,
        ensure: bool,
        prepare: PrepareSubscription | None = None,
        previous_inputs: PreviousInputs | None = None,
        merge_existing_selection: bool = True,
    ) -> dict:
        owner = require_subscription_scope(actor)
        context = await self._context(actor, context)
        action = "subscription.ensure" if ensure else "subscription.create"
        if (old := await self._replay(actor, action, key, payload, previous_inputs=previous_inputs)) is not None:
            return old
        revision, config = await _config(self.db)
        body, warnings = await self._creation_body(payload, prepare)
        data = self._creation_data(config, body)
        await self._target(data, root_check=True, run_check=data["lifecycle"] == "active")
        creation = _Creation(actor, owner, context, ensure, merge_existing_selection, revision, config, data, warnings if prepare else None)
        try:
            _, result = await self.requests.execute(actor.key, action, key, payload, partial(self._create_in, creation))
        except MediaWorkflowError as exc:
            if not warnings:
                raise
            raise MediaWorkflowError(exc.code, exc.message, retryable=exc.retryable, details={**(exc.details or {}), "warnings": warnings}) from exc
        return result

    async def _creation_body(self, payload: dict, prepare: PrepareSubscription | None) -> tuple[dict, list[dict]]:
        """The payload with a bare target's default root filled in, after the optional compatibility preparer."""
        input_body = payload
        target = payload.get("target")
        if isinstance(target, dict) and target.get("binding_id") and target.get("root_id") is None:
            account = await self.db.fetchone("SELECT default_root_id FROM mw_cloud_accounts WHERE binding_id=?", (target["binding_id"],))
            input_body = {**payload, "target": {**target, "root_id": account["default_root_id"] if account else "0"}}
        return await prepare(input_body) if prepare else (input_body, [])

    def _creation_data(self, config: MediaConfig, body: dict) -> dict:
        defaults = {
            "policy": _initial_policy(config),
            "schedule": {"enabled": False, "cron": config.cron, "timezone": config.timezone},
        }
        data = _merge(defaults, body)
        data["policy"] = _definition_policy(config, body.get("policy"))
        if data.get("target") is None and config.subscription_defaults.target is not None:
            data["target"] = config.subscription_defaults.target.model_dump(mode="json")
        data = _validate(data)
        if data["run_immediately"]:
            self._require_handler("subscription.run")
            if data["lifecycle"] != "active":
                raise MediaWorkflowError("INVALID_STATE", "paused subscriptions cannot run immediately")
        return data

    async def _create_in(self, creation: _Creation, tx: SqlTransaction) -> tuple[int, dict]:
        data, owner, context = creation.data, creation.owner, creation.context
        current, configuration = await _config(tx)
        if current != creation.revision:
            raise MediaWorkflowError("REVISION_CONFLICT", "media configuration changed during subscription creation")
        await self._require_verified_target(tx, data["target"]["binding_id"])
        source_snapshot = await self._sources_in(tx, configuration, data["target"]["binding_id"])
        previous = await self.store.find_in(tx, owner, data)
        created = previous is None
        if previous:
            changed = await self._existing_in(tx, creation, previous, source_snapshot)
        else:
            self._check_active(data, creation.config, source_snapshot)
            await self._valid_profile(tx, data)
            previous = await self.store.insert_in(tx, owner, creation.actor.key, context.origin, data, self.jobs.clock())
            await self._schedule(tx, previous, data)
            changed = True
        item = await self.store.get(previous, owner, tx=tx)
        raw = await self.store.get(previous, owner, tx=tx, private=True)
        initial = asdict(await self._run_in(tx, raw, current, configuration, context)) if data["run_immediately"] else None
        await self._event(tx, context, item, change=("created" if created else "updated") if changed else None)
        result = {"subscription": self._with_sources(item, raw, configuration, source_snapshot), "initial_job": initial}
        if creation.ensure:
            result.update(created=created, changed=changed)
        if creation.warnings is not None:
            result["compatibility_warnings"] = creation.warnings
        return (201 if created else 200), result

    async def _existing_in(self, tx: SqlTransaction, creation: _Creation, previous: str, source_snapshot: dict) -> bool:
        """Revive an archived duplicate, refuse a live one on create, or merge the selection on ensure; True when it changed."""
        data, owner = creation.data, creation.owner
        saved = await self.store.get(previous, owner, tx=tx, private=True)
        if saved["lifecycle"] == "archived":
            pending = await tx.fetchone(
                """SELECT 1 FROM mw_jobs WHERE subject_ref=? AND owner_key=? AND (
                   kind='subscription.run' AND state NOT IN ('succeeded','partial_success','failed','cancelled') OR
                   kind='subscription.cleanup' AND state NOT IN ('succeeded','cancelled')) LIMIT 1""",
                (previous, owner),
            )
            if pending:
                raise MediaWorkflowError("JOB_ALREADY_ACTIVE", "订阅仍有未完成的运行或清理，请先完成核验")
            self._check_active({**data, "manual_sources": saved["manual_sources"]}, creation.config, source_snapshot)
            await self._valid_profile(tx, data)
            await self.store.replace_in(tx, previous, owner, data, self.jobs.clock())
            await tx.execute(
                "UPDATE mw_subscriptions SET created_at_ms=?,updated_at_ms=?,created_origin=?,created_by=? WHERE subscription_id=?",
                (self.jobs.clock(), self.jobs.clock(), creation.context.origin, creation.actor.key, previous),
            )
            await self._schedule(tx, previous, data)
            return True
        if not creation.ensure:
            raise MediaWorkflowError("SUBSCRIPTION_EXISTS", "subscription already exists", details={"existing_id": previous})
        if not creation.merge_existing_selection:
            return False
        merged = merge_selection(saved["media_type"], saved["selection"], data["selection"])
        if merged == saved["selection"]:
            return False
        await self.store.replace_in(tx, previous, owner, {**saved, "selection": merged, "completion": "unknown"}, self.jobs.clock())
        return True

    async def update(
        self,
        actor: MediaActor,
        subscription_id: str,
        expected_revision: int,
        patch: dict,
        request_key: str,
        *,
        context: CommandContext | None = None,
    ) -> dict:
        if {"media_type", "tmdb_id", "lifecycle", "run_immediately"} & patch.keys():
            raise MediaWorkflowError("VALIDATION_ERROR", "use the dedicated command for lifecycle changes; media identity is fixed")
        return await self._edit(actor, subscription_id, expected_revision, patch, request_key, "update", context=context)

    async def pause(self, actor, subscription_id, expected_revision, request_key, *, context=None) -> dict:
        return await self._edit(actor, subscription_id, expected_revision, {"lifecycle": "paused"}, request_key, "pause", context=context)

    async def resume(self, actor, subscription_id, expected_revision, request_key, *, context=None) -> dict:
        return await self._edit(actor, subscription_id, expected_revision, {"lifecycle": "active"}, request_key, "resume", context=context)

    async def archive(self, actor, subscription_id, expected_revision, request_key, *, context=None) -> dict:
        return await self._edit(actor, subscription_id, expected_revision, {}, request_key, "archive", context=context)

    async def _edit(
        self,
        actor: MediaActor,
        subscription_id: str,
        expected_revision: int | None,
        patch: dict,
        key: str,
        action: str,
        *,
        context: CommandContext | None,
    ) -> dict:
        owner = require_subscription_scope(actor)
        context = await self._context(actor, context)
        request = {"subscription_id": subscription_id, "expected_revision": expected_revision, "patch": patch}
        op = "subscription." + action
        if (old := await self._replay(actor, op, key, request)) is not None:
            return old
        command = await self._prepare_edit(owner, subscription_id, expected_revision, patch, action, context)
        _, result = await self.requests.execute(actor.key, op, key, request, command)
        return result

    async def _prepare_edit(
        self, owner: str, subscription_id: str, expected_revision: int | None, patch: dict, action: str, context: CommandContext
    ) -> CommandHandler:
        current = await self.store.get(subscription_id, owner, private=True)
        self.store.revision(current, expected_revision)
        if current["lifecycle"] == "archived":
            raise MediaWorkflowError("INVALID_STATE", "subscription was archived")
        changes = _merge(_saved_data(current), patch)
        _, configuration = await _config(self.db)
        changes["policy"] = _definition_policy(configuration, patch.get("policy"), current["policy"])
        if "selection" in patch:
            changes["selection"] = patch["selection"]
        data = _validate(changes)
        if action == "archive":
            data["lifecycle"] = "archived"
        scope_changed = current["target"] != data["target"]
        activating = current["lifecycle"] != "active" and data["lifecycle"] == "active"
        verify_target = scope_changed or activating or (data["lifecycle"] == "active" and "policy" in patch)
        if verify_target:
            await self._target(data, root_check=scope_changed or activating, run_check=data["lifecycle"] == "active")
        return partial(self._edit_in, _Edit(owner, subscription_id, current["revision"], patch, action, context, data, verify_target))

    async def _edit_in(self, edit: _Edit, tx: SqlTransaction) -> tuple[int, dict]:
        data, owner, subscription_id = edit.data, edit.owner, edit.subscription_id
        item = await self.store.get(subscription_id, owner, tx=tx, private=True)
        self.store.revision(item, edit.revision)
        if edit.verify_target:
            await self._require_verified_target(tx, data["target"]["binding_id"])
        if "legacy_schedule_review" in item:
            data["legacy_schedule_review"] = _legacy_schedule_review(item, edit.patch, data)
        if edit.action == "archive" and await self.store.active_run_in(tx, subscription_id, owner):
            raise MediaWorkflowError("JOB_ALREADY_ACTIVE", "subscription has an active run")
        other = await self.store.find_in(tx, owner, data)
        if other and other != subscription_id:
            raise MediaWorkflowError("SUBSCRIPTION_EXISTS", "subscription already exists", details={"existing_id": other})
        config_revision, config = await _config(tx)
        source_snapshot = await self._sources_in(tx, config, data["target"]["binding_id"])
        self._check_active({**data, "manual_sources": item["manual_sources"]}, config, source_snapshot)
        if edit.action != "archive":
            await self._valid_profile(tx, data)
        changed_inventory = any(item[name] != data[name] for name in ("selection", "policy", "target", "variant", "strm_profile_id"))
        data["completion"] = "unknown" if changed_inventory else item["completion"]
        await self.store.replace_in(tx, subscription_id, owner, data, self.jobs.clock())
        await self._schedule(tx, subscription_id, data)
        result = await self.store.get(subscription_id, owner, tx=tx)
        if edit.action == "archive":
            await self._archive_cleanup_in(tx, item, config, config_revision, edit.context, f"archive:{subscription_id}:{result['revision']}")
        change = {"update": "updated", "pause": "paused", "resume": "resumed", "archive": "archived"}[edit.action]
        await self._event(tx, edit.context, result, change=change)
        return 200, self._with_sources(result, {**data, "manual_sources": item["manual_sources"]}, config, source_snapshot)

    async def _archive_cleanup_in(
        self, tx: SqlTransaction, item: dict, config: MediaConfig, config_revision: int, context: CommandContext, dedupe: str
    ) -> None:
        from application.usecases.media_workflows.subscription_lifecycle import enqueue_cleanup, freeze_cleanup

        manifest = await freeze_cleanup(tx, item, policy=config.subscription_defaults.cleanup)
        if manifest["actions"]:
            await enqueue_cleanup(tx, self.jobs, context, config_revision, manifest, dedupe=dedupe)

    async def run(
        self,
        actor: MediaActor,
        subscription_id: str,
        expected_revision: int,
        request_key: str,
        *,
        context: CommandContext | None = None,
    ) -> JobReceipt:
        owner = require_subscription_scope(actor)
        context = await self._context(actor, context)
        request = {"subscription_id": subscription_id, "expected_revision": expected_revision}
        operation = "subscription.run"
        if (old := await self._replay(actor, operation, request_key, request)) is not None:
            return JobReceipt(**old)
        self._require_handler(operation)
        current = await self.store.get(subscription_id, owner, private=True)
        self.store.revision(current, expected_revision)
        async with self.db.transaction() as tx:
            active = await self.store.active_run_in(tx, subscription_id, owner)
        if active is None:
            if current["lifecycle"] != "active":
                raise MediaWorkflowError("INVALID_STATE", "only an active subscription can run")
            await self._target(current, root_check=False, run_check=True)

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            item = await self.store.get(subscription_id, owner, tx=tx, private=True)
            self.store.revision(item, expected_revision)
            return 202, asdict(await self._run_in(tx, item, *await _config(tx), context))

        _, result = await self.requests.execute(actor.key, operation, request_key, request, command)
        return JobReceipt(**result)

    async def _run_in(
        self,
        tx: SqlTransaction,
        item: dict,
        revision: int,
        config: MediaConfig,
        context: CommandContext,
        *,
        parent: str | None = None,
        refetch: dict | None = None,
    ) -> JobReceipt:
        self._require_handler("subscription.run")
        if active := await self.store.active_run_in(tx, item["subscription_id"], item["owner_key"]):
            return JobReceipt(**dict(active), created=False)
        if item["lifecycle"] != "active" and not (refetch is not None and item["lifecycle"] == "paused"):
            raise MediaWorkflowError("INVALID_STATE", "only an active subscription can run")
        item = {**item, "policy": _effective_policy(item["policy"], config)}
        if item["policy"].get("organize") is None:
            item = {
                **item,
                "policy": {
                    **item["policy"],
                    "organize": any(rule.media_type in {None, item["media_type"]} for rule in config.organization.rules),
                },
            }
        await self._require_verified_target(tx, item["target"]["binding_id"])
        source_snapshot = await self._sources_in(tx, config, item["target"]["binding_id"])
        self._check_active(item, config, source_snapshot)
        await self._valid_profile(tx, item)
        enabled, excluded = self._usable_sources(item, config, source_snapshot)
        target_provider = source_snapshot["target_provider"]
        target_snapshot = {**item["target"], "provider_id": target_provider, "strm_profile_id": item["strm_profile_id"]}
        if item["policy"]["generate_strm"]:
            store = StrmStore(self.db)
            profile = await store.get(item["strm_profile_id"], tx=tx)
            fields = {*StrmProfile.model_fields, "profile_id", "revision", "raw_account_label"}
            target_snapshot.update(
                strm_profile={key: value for key, value in profile.items() if key in fields},
                mappings=await store.mappings(tx, profile),
            )
        cleanup = config.subscription_defaults.cleanup
        exclusions = set(refetch["excluded_file_ids"]) if refetch else set()
        if refetch is None and (cleanup.upgrade_cloud_for(item["target"]["binding_id"]) or cleanup.upgrade_strm_for(item["target"]["binding_id"])):
            rows = await tx.fetchall(
                """SELECT d.season,d.episode,d.file_id,d.identity_json FROM mw_subscription_deliveries d
                   JOIN mw_subscription_items i USING(subscription_id,season,episode,binding_id,file_id)
                   JOIN mw_cloud_files f USING(binding_id,file_id)
                   WHERE d.subscription_id=? AND f.state='present' AND d.binding_id=?""",
                (item["subscription_id"], item["target"]["binding_id"]),
            )
            if rows:
                item = {**item, "upgrade_baseline": {f"{row['season']}:{row['episode']}": json.loads(row["identity_json"]) for row in rows}}
                exclusions.update(row["file_id"] for row in rows)
        if exclusions:
            item = {**item, "refetch_excluded_file_ids": sorted(exclusions)}
        frozen = {
            "subscription_id": item["subscription_id"],
            "subscription_revision": item["revision"],
            "subscription": item,
            "effective_sources": enabled,
            "excluded_sources": excluded,
            "telegram_generation": source_snapshot.get("telegram_generation"),
            "re0_generation": source_snapshot.get("re0_generation"),
            "target_snapshot": target_snapshot,
            "task_timeout_seconds": item["policy"]["task_timeout_seconds"],
            **({"refetch": refetch} if refetch is not None else {}),
        }
        return await self.jobs.create_in(
            tx,
            JobCommand(
                "subscription.run",
                item["subscription_id"],
                uuid4().hex,
                frozen,
                revision,
                item["owner_key"],
                context,
                parent_job_id=parent,
            ),
        )

    async def schedule_in(self, tx: SqlTransaction, occurrence: ScheduleOccurrence) -> str | None:
        if not self.job_available("subscription.run"):
            return None
        item = await self.store.get(occurrence.subject_id, LIBRARY_OWNER, tx=tx, private=True)
        if item["lifecycle"] != "active" or not item["schedule"]["enabled"]:
            return None
        revision, config = await _config(tx, occurrence.config_revision)
        try:
            if review := item.get("legacy_schedule_review"):
                # An older release could already have scheduled the placeholder before this restart.
                item["schedule"]["enabled"] = False
                await self.store.replace_in(tx, occurrence.subject_id, LIBRARY_OWNER, item, occurrence.now_ms)
                await self._schedule(tx, occurrence.subject_id, item)
                await self._event(tx, occurrence.context, await self.store.get(occurrence.subject_id, LIBRARY_OWNER, tx=tx))
                raise MediaWorkflowError("LEGACY_SCHEDULE_REVIEW_REQUIRED", "请选择旧订阅的计划表达式和时区", details={"reason": review})
            return (await self._run_in(tx, item, revision, config, occurrence.context)).job_id
        except MediaWorkflowError as exc:
            if exc.code not in {"SEARCH_NOT_CONFIGURED", "INVALID_STATE", "VALIDATION_ERROR", "LEGACY_SCHEDULE_REVIEW_REQUIRED"}:
                raise
            await self.jobs.events.append_in(
                tx,
                "log.recorded",
                context=occurrence.context,
                owner_key=LIBRARY_OWNER,
                subscription_id=item["subscription_id"],
                code=exc.code,
                level="WARNING",
                payload={"message": "scheduled subscription was not accepted"},
            )
            return None

    async def items(self, actor: MediaActor, subscription_id: str, **filters) -> dict:
        return await self.store.items(subscription_id, require_subscription_scope(actor), **filters)

    async def runs(self, actor: MediaActor, subscription_id: str, *, cursor: str | None, limit: int) -> dict:
        owner = require_subscription_scope(actor)
        await self.store.get(subscription_id, owner)
        return await self.jobs.list(view="history", owner_key=owner, kind="subscription.run", subject_ref=subscription_id, cursor=cursor, limit=limit)

    async def sources(self, actor: MediaActor, subscription_id: str) -> dict:
        item = await self.store.get(subscription_id, require_subscription_scope(actor), private=True)
        return {"items": [_public_source(source) for source in item["manual_sources"]], "revision": item["revision"], "next_cursor": None}

    async def _manual_source_run_exclusion(self, tx: SqlTransaction, item: dict, source: dict) -> str | None:
        if not source["enabled"]:
            return "MANUAL_SOURCE_DISABLED"
        _, config = await _config(tx)
        policy = _effective_policy(item["policy"], config)
        target_provider = (await tx.fetchone("SELECT provider_id FROM mw_bindings WHERE binding_id=?", (item["target"]["binding_id"],)))[0]
        if not _allow_manual_source(source, policy, target_provider):
            return "SOURCE_PROVIDER_UNAVAILABLE"
        snapshot = await self._sources_in(tx, config, item["target"]["binding_id"])
        manual = {**item, "policy": {**policy, "search_sources": ["manual"]}, "manual_sources": [source]}
        _, excluded = self._usable_sources(manual, config, snapshot)
        return excluded[0]["reason"] if excluded else None

    async def add_source(self, actor, subscription_id, expected_revision, url, password, request_key, *, resource_kind=None, context=None) -> dict:
        return await self._source_edit(
            actor,
            subscription_id,
            expected_revision,
            None,
            {"url": url, "password": password, "resource_kind": resource_kind},
            request_key,
            action="add",
            context=context,
        )

    async def update_source(self, actor, subscription_id, expected_revision, source_id, patch, request_key, *, context=None) -> dict:
        return await self._source_edit(actor, subscription_id, expected_revision, source_id, patch, request_key, action="patch", context=context)

    async def remove_source(self, actor, subscription_id, expected_revision, source_id, request_key, *, context=None) -> dict:
        return await self._source_edit(actor, subscription_id, expected_revision, source_id, {}, request_key, action="remove", context=context)

    async def _source_edit(self, actor, subscription_id, expected_revision, source_id, patch, key, *, action, context) -> dict:
        owner = require_subscription_scope(actor)
        context = await self._context(actor, context)
        payload = {"subscription_id": subscription_id, "expected_revision": expected_revision, "source_id": source_id, **patch}
        edit = _SourceEdit(owner, subscription_id, expected_revision, source_id, patch, action, context)
        _, result = await self.requests.execute(actor.key, f"subscription.source.{action}", key, payload, partial(self._source_edit_in, edit))
        return result

    async def _source_edit_in(self, edit: _SourceEdit, tx: SqlTransaction) -> tuple[int, dict]:
        item = await self.store.get(edit.subscription_id, edit.owner, tx=tx, private=True)
        self.store.revision(item, edit.expected_revision)
        if item["lifecycle"] == "archived":
            raise MediaWorkflowError("INVALID_STATE", "subscription was archived")
        sources = item["manual_sources"]
        old, index = _manual_source(sources, edit.source_id)
        now = self.jobs.clock()
        if edit.action == "remove":
            await self.secrets.revoke(old["secret_ref"], purpose="share_access", owner_ref=edit.subscription_id, now_ms=now, tx=tx)
            sources.pop(index)
            result = None
        elif old and not ({"url", "password", "resource_kind"} & edit.patch.keys()):
            result = _rechecked_source(old, edit.patch)
            sources[index] = result
        else:
            result = await self._put_source_in(tx, edit, item, sources, old, index, now)
            if isinstance(result, _DuplicateSource):
                return 200, {
                    "source": _public_source(result.source),
                    "revision": item["revision"],
                    "run_exclusion": await self._manual_source_run_exclusion(tx, item, result.source),
                }
        await self.store.sources_in(tx, edit.subscription_id, edit.owner, sources, now)
        updated = await self.store.get(edit.subscription_id, edit.owner, tx=tx)
        await self._event(tx, edit.context, updated, change="updated")
        change = {"source": _public_source(result) if result else None, "revision": updated["revision"]}
        if edit.action == "add":
            change["run_exclusion"] = await self._manual_source_run_exclusion(tx, item, result)
        return 200, change

    async def _put_source_in(
        self, tx: SqlTransaction, edit: _SourceEdit, item: dict, sources: list[dict], old: dict | None, index: int | None, now: int
    ) -> dict | _DuplicateSource:
        """Store a new or re-pointed manual source; a reference the subscription already has comes back as a duplicate."""
        kind, provider, identity, url, password = await self._classified_source_in(tx, edit, item, old, now)
        identity_hash = hashlib.sha256(f"{kind}:{provider or ''}:{identity}".encode()).hexdigest()
        duplicate = next((entry for entry in sources if entry.get("identity_hash") == identity_hash and entry is not old), None)
        if duplicate:
            if edit.action == "add":
                return _DuplicateSource(duplicate)
            raise MediaWorkflowError("IDEMPOTENCY_CONFLICT", "manual source duplicates an existing reference")
        reference = await self.secrets.put(
            {"url": url, "password": password},
            purpose="share_access",
            owner_ref=edit.subscription_id,
            created_at_ms=now,
            tx=tx,
        )
        result = _new_source(edit, old, kind, provider, reference, identity_hash)
        if old:
            sources[index] = result
            await self.secrets.revoke(old["secret_ref"], purpose="share_access", owner_ref=edit.subscription_id, now_ms=now, tx=tx)
        else:
            if len(sources) >= 500:
                raise MediaWorkflowError("VALIDATION_ERROR", "manual source limit exceeded")
            sources.append(result)
        return result

    async def _classified_source_in(
        self, tx: SqlTransaction, edit: _SourceEdit, item: dict, old: dict | None, now: int
    ) -> tuple[str, str | None, str, str, str | None]:
        """Classify the URL and password the edit keeps or replaces, and enforce the subscription's provider policy."""
        stored = await self.secrets.get(old["secret_ref"], purpose="share_access", owner_ref=edit.subscription_id, now_ms=now, tx=tx) if old else {}
        url = edit.patch.get("url", stored.get("url"))
        password = edit.patch.get("password", stored.get("password"))
        if not isinstance(url, str) or not url.strip():
            raise MediaWorkflowError("VALIDATION_ERROR", "manual source requires a resource URL")
        kind, provider, identity, password = classify_resource(url, password)
        if edit.patch.get("resource_kind") is not None and edit.patch["resource_kind"] != kind:
            raise MediaWorkflowError("VALIDATION_ERROR", "manual source resource type does not match the URL")
        _, config = await _config(tx)
        policy = _effective_policy(item["policy"], config)
        target_provider = (await tx.fetchone("SELECT provider_id FROM mw_bindings WHERE binding_id=?", (item["target"]["binding_id"],)))[0]
        permitted = _allow_manual_source({"resource_kind": kind, "provider_id": provider}, policy, target_provider)
        if not permitted and item["lifecycle"] == "active":
            raise MediaWorkflowError("RAPID_DISABLED_BY_POLICY", "manual share provider is disabled for this subscription")
        return kind, provider, identity, url, password

    async def revalidate_source(self, actor, subscription_id, expected_revision, source_id, request_key, *, context=None) -> JobReceipt:
        owner = require_subscription_scope(actor)
        context = await self._context(actor, context)
        request = {"subscription_id": subscription_id, "source_id": source_id, "expected_revision": expected_revision}

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            self._require_handler("subscription.search")
            item = await self.store.get(subscription_id, owner, tx=tx, private=True)
            self.store.revision(item, expected_revision)
            source = next((row for row in item["manual_sources"] if row["source_id"] == source_id), None)
            if source is None:
                raise MediaWorkflowError("NOT_FOUND", "subscription manual source was not found")
            revision, config = await _config(tx)
            item = {**item, "policy": _effective_policy(item["policy"], config)}
            source_snapshot = await self._sources_in(tx, config, item["target"]["binding_id"])
            enabled, excluded = self._usable_sources(item, config, source_snapshot)
            frozen = {
                "mode": "source_recheck",
                "subscription_id": subscription_id,
                "subscription_revision": item["revision"],
                "subscription": item,
                "effective_sources": enabled,
                "excluded_sources": excluded,
                "telegram_generation": source_snapshot.get("telegram_generation"),
                "re0_generation": source_snapshot.get("re0_generation"),
                "target_snapshot": {**item["target"], "provider_id": source_snapshot["target_provider"]},
                "source_id": source_id,
                "source_revision": source["revision"],
            }
            receipt = await self.jobs.create_in(
                tx,
                JobCommand(
                    "subscription.search",
                    subscription_id,
                    uuid4().hex,
                    frozen,
                    revision,
                    owner,
                    context,
                ),
            )
            return 202, asdict(receipt)

        _, result = await self.requests.execute(actor.key, "subscription.source.revalidate", request_key, request, command)
        return JobReceipt(**result)

    async def batch_run(self, actor: MediaActor, request_key: str, *, context: CommandContext | None = None) -> JobReceipt:
        owner = require_subscription_scope(actor)
        context = await self._context(actor, context)

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            self._require_handler("subscription.run")
            self._require_handler("subscription.batch_run")
            payload = {"scope": "all_active"}
            revision, _ = await _config(tx)
            receipt = await self.jobs.create_in(
                tx,
                JobCommand(
                    "subscription.batch_run",
                    owner,
                    uuid4().hex,
                    payload,
                    revision,
                    owner,
                    context,
                ),
            )
            await self.store.freeze_batch_in(tx, receipt.job_id, owner, self.jobs.clock())
            return 202, asdict(receipt)

        _, result = await self.requests.execute(actor.key, "subscription.batch_run", request_key, {"scope": "all_active"}, command)
        return JobReceipt(**result)

    async def batch_items(self, actor: MediaActor, batch_id: str, *, cursor: int = -1, limit: int = 50) -> dict:
        page = await self.store.batch_items(batch_id, require_subscription_scope(actor), cursor=cursor, limit=limit)
        for item in page["items"]:
            item.pop("step_key", None)
        return page

    async def batch_edit(self, actor: MediaActor, action: str, items: list[dict], request_key: str, *, context=None) -> dict:
        owner = require_subscription_scope(actor)
        context = await self._context(actor, context)
        request = {"action": action, "items": items}
        operation = "subscription.batch_edit"
        if (previous := await self._replay(actor, operation, request_key, request)) is not None:
            return previous
        patch = {"pause": {"lifecycle": "paused"}, "resume": {"lifecycle": "active"}, "archive": {}}[action]
        prepared: list[tuple[str, dict, CommandHandler | MediaWorkflowError]] = []
        for item in items:
            subscription_id, revision = item["subscription_id"], item["expected_revision"]
            leaf_key = hashlib.sha256(f"{request_key}:{subscription_id}".encode()).hexdigest()
            leaf_request = {"subscription_id": subscription_id, "expected_revision": revision, "patch": patch}
            try:
                edit = await self._prepare_edit(owner, subscription_id, revision, patch, action, context)
            except MediaWorkflowError as exc:
                prepared.append((leaf_key, leaf_request, exc))
            else:
                prepared.append((leaf_key, leaf_request, edit))

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            results = []
            for leaf_key, leaf_request, edit in prepared:
                subscription_id = leaf_request["subscription_id"]

                async def apply(leaf_tx, edit=edit):
                    if isinstance(edit, MediaWorkflowError):
                        raise edit
                    return await edit(leaf_tx)

                try:
                    async with tx.savepoint() as leaf_tx:
                        _, updated = await self.requests.execute_in(leaf_tx, actor.key, "subscription." + action, leaf_key, leaf_request, apply)
                except MediaWorkflowError as exc:
                    results.append({"subscription_id": subscription_id, "status": "failed", "reason": exc.code})
                else:
                    results.append({"subscription_id": subscription_id, "status": "updated", "revision": updated["revision"]})
            return 200, {"items": results}

        _, result = await self.requests.execute(actor.key, operation, request_key, request, command)
        return result

    def register(self, registry: JobRegistry) -> None:
        registry.register("subscription.batch_run", self.handle_batch_run)

    async def handle_batch_run(self, execution: JobExecution) -> JobOutcome:
        owner, batch = execution.job["owner_key"], execution.claim.job_id
        while True:
            page = await self.store.batch_items(batch, owner, limit=100, pending=True)
            if not page["items"]:
                break
            for leaf in page["items"]:
                await self._apply_batch_item(execution, leaf)
        counts = await self.db.fetchall(
            """SELECT json_extract(checkpoint_json,'$.status') AS state,count(*) AS n FROM mw_job_steps
               WHERE job_id=? AND step_key LIKE 'subscription:%' GROUP BY 1""",
            (batch,),
        )
        results = {row["state"]: row["n"] for row in counts if row["state"]}
        if not results.get("failed"):
            return JobOutcome("succeeded", result={"counts": results})
        return JobOutcome("partial_success", result={"counts": results}, code="SUBSCRIPTION_BATCH_PARTIAL", message=_batch_summary(results))

    async def _apply_batch_item(self, execution: JobExecution, leaf: dict) -> None:
        owner, subscription_id = execution.job["owner_key"], leaf["subscription_id"]
        try:
            observed = await self.store.get(subscription_id, owner, private=True)
            if observed["lifecycle"] == "active" and observed["revision"] == leaf["observed_revision"]:
                async with self.db.transaction() as tx:
                    existing = await self.store.active_run_in(tx, subscription_id, owner)
                if not existing:
                    await self._target(observed, root_check=False, run_check=True)
            problem = None
        except MediaWorkflowError as exc:
            problem = exc.code
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
            result = {"subscription_id": subscription_id, "observed_revision": leaf["observed_revision"], "child_job_id": None}
            item = await self.store.get(subscription_id, owner, tx=tx, private=True)
            if item["lifecycle"] != "active":
                result.update(status="skipped", reason="SUBSCRIPTION_NOT_ACTIVE")
            elif item["revision"] != leaf["observed_revision"]:
                result.update(status="failed", reason="REVISION_CONFLICT")
            elif problem:
                result.update(status="failed", reason=problem)
            else:
                try:
                    receipt = await self._run_in(
                        tx,
                        item,
                        *await _config(tx, job["config_revision"]),
                        execution.context,
                        parent=job["job_id"],
                    )
                except MediaWorkflowError as exc:
                    result.update(status="failed", reason=exc.code)
                else:
                    result.update(status="created" if receipt.created else "reused", child_job_id=receipt.job_id, reason=None)
            state = "failed" if result["status"] == "failed" else "confirmed"
            await self.jobs.checkpoint_in(tx, execution.claim, leaf["step_key"], {"state": state, **result})


def _batch_summary(counts: dict) -> str:
    """任务中心「需要处理」卡片上批量运行的原因：几个开始运行、几个没能开始、几个跳过（每个订阅的原因在批量明细里）。"""
    started = counts.get("created", 0) + counts.get("reused", 0)
    summary = f"共 {sum(counts.values())} 个订阅：{started} 个开始运行，{counts.get('failed', 0)} 个没能开始"
    return summary + (f"，{counts['skipped']} 个跳过" if counts.get("skipped") else "")


def _legacy_schedule_review(item: dict, patch: dict, data: dict) -> object:
    """An imported subscription keeps its schedule review until an edit picks both the cron expression and the timezone."""
    schedule_patch = patch.get("schedule") or {}
    review = None if {"cron", "timezone"} <= schedule_patch.keys() else item["legacy_schedule_review"]
    if review and data["schedule"]["enabled"] and (data["lifecycle"] == "active" or schedule_patch.get("enabled")):
        raise MediaWorkflowError("LEGACY_SCHEDULE_REVIEW_REQUIRED", "请选择旧订阅的计划表达式和时区", details={"reason": review})
    return review


SubscriptionCommands = SubscriptionUsecase
