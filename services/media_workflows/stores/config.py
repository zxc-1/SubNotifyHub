import json
from time import time_ns

from pydantic import ValidationError

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.config import MediaConfig, SubscriptionTarget
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.library.planner import validate_organization_rules
from services.media_workflows.stores.outbox import outbox_state_counts

_CONFIG_QUERY = """SELECT c.revision,c.payload_json FROM mw_runtime_control r
                   JOIN mw_config_versions c ON c.revision=r.active_config_revision WHERE r.singleton=1"""


def requested_subscription_directory(patch: dict) -> SubscriptionTarget | None:
    defaults = patch.get("subscription_defaults")
    if not isinstance(defaults, dict) or defaults.get("target") is None:
        return None
    try:
        return SubscriptionTarget.model_validate(defaults["target"])
    except ValidationError:
        raise MediaWorkflowError("VALIDATION_ERROR", "订阅默认目录必须同时提供有效的 binding_id 和 root_id") from None


def _merge(current: dict, patch: dict, path: tuple[str, ...] = ()) -> dict:
    merged = current.copy()
    for key, value in patch.items():
        replace_accounts = path == ("subscription_defaults", "cleanup") and key in {"accounts", "upgrade_accounts"}
        replace_accounts |= path == ("strm",) and key == "url_parameters"
        merged[key] = (
            _merge(merged[key], value, (*path, key)) if not replace_accounts and isinstance(merged.get(key), dict) and isinstance(value, dict) else value
        )
    return merged


def _view(row) -> dict:
    config = MediaConfig.model_validate_json(row["payload_json"])
    values = config.model_dump(mode="json")
    refs = {key: bool(getattr(config.search, key).credential_ref) for key in ("dian115", "re0", "tg_private")}
    return {"revision": row["revision"], "values": values, "secret_status": refs}


class ConfigStore:
    def __init__(self, db: Db):
        self.db = db

    async def backend_identity(self) -> str:
        row = await self.db.fetchone("SELECT runtime_instance_id FROM mw_runtime_control WHERE singleton=1")
        return "native:" + row[0]

    async def get(self, *, tx: SqlTransaction | None = None) -> dict:
        return _view(await (tx or self.db).fetchone(_CONFIG_QUERY))

    async def proposed_in(self, tx: SqlTransaction, expected_revision: int, patch: dict) -> MediaConfig:
        row = await tx.fetchone(_CONFIG_QUERY)
        if row["revision"] != expected_revision:
            raise MediaWorkflowError("REVISION_CONFLICT", "配置版本已变化", details={"current_revision": row["revision"]})
        # Directory IDs are scoped to their account. Never complete a partial pair from the old revision.
        requested_subscription_directory(patch)
        try:
            config = MediaConfig.model_validate(_merge(json.loads(row["payload_json"]), patch))
            validate_organization_rules(config.organization.rules)
            return config
        except ValidationError as exc:
            fields = [{"loc": list(e["loc"]), "type": e["type"]} for e in exc.errors(include_input=False)]
            raise MediaWorkflowError("VALIDATION_ERROR", "媒体配置校验失败", details={"fields": fields}) from None

    async def update_in(self, tx: SqlTransaction, expected_revision: int, patch: dict, actor_key: str, *, credential_command: bool = False) -> dict:
        search = patch.get("search")
        if not credential_command and isinstance(search, dict):
            for key in ("tg_private", "dian115", "re0"):
                section = search.get(key)
                if isinstance(section, dict) and {"session_ref", "credential_ref"} & section.keys():
                    raise MediaWorkflowError("VALIDATION_ERROR", "请使用来源凭据或账号授权接口更新密钥引用")
        config = await self.proposed_in(tx, expected_revision, patch)
        revision = expected_revision + 1
        await tx.execute("INSERT INTO mw_config_versions VALUES(?,?,?,?)", (revision, config.model_dump_json(), actor_key, time_ns() // 1_000_000))
        await tx.execute("UPDATE mw_runtime_control SET active_config_revision=? WHERE singleton=1", (revision,))
        return _view(await tx.fetchone(_CONFIG_QUERY))

    async def queue_in(self, tx: SqlTransaction, expected_revision: int, paused: bool | None, scheduler_paused: bool | None) -> dict:
        if paused is None and scheduler_paused is None:
            raise MediaWorkflowError("VALIDATION_ERROR", "请至少指定一种队列状态")
        changed = await tx.execute(
            """UPDATE mw_runtime_control SET queue_paused=COALESCE(?,queue_paused), scheduler_paused=COALESCE(?,scheduler_paused),
                revision=revision+1 WHERE singleton=1 AND revision=?""",
            (paused, scheduler_paused, expected_revision),
        )
        row = await tx.fetchone("SELECT queue_paused,scheduler_paused,revision FROM mw_runtime_control WHERE singleton=1")
        if not changed:
            raise MediaWorkflowError("REVISION_CONFLICT", "队列版本已变化", details={"current_revision": row["revision"]})
        return {"queue_paused": bool(row["queue_paused"]), "scheduler_paused": bool(row["scheduler_paused"]), "revision": row["revision"]}

    async def health(self, now: int) -> dict:
        row = await self.db.fetchone(
            """SELECT r.queue_paused,r.scheduler_paused,r.revision AS queue_revision,
                (SELECT MIN(created_at_ms) FROM mw_jobs WHERE state='queued') AS oldest,
                (SELECT COUNT(*) FROM mw_jobs WHERE lease_owner IS NOT NULL AND lease_until_ms<=?) AS stale_lease_count,
                (SELECT COUNT(*) FROM mw_operation_receipts WHERE state IN ('unknown','dispatched')) AS pending_unknown_count,
                (SELECT MAX(finished_at_ms) FROM mw_jobs) AS last_finished
               FROM mw_runtime_control r WHERE singleton=1""",
            (now,),
        )
        from services.media_workflows.stores.events import timestamp

        values = dict(row)
        values["oldest_queued_at"] = timestamp(values.pop("oldest"))
        values["last_finished_at"] = timestamp(values.pop("last_finished"))
        values["outbox"] = await outbox_state_counts(self.db)
        return values
