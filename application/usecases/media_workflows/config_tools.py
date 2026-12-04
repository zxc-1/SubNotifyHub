"""Import portable media settings and check configured services."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from application.usecases.media_workflows import LIBRARY_OWNER
from core.notifier_types import parse_notifier_types
from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.config import MediaConfig, TelegramProxy
from services.media_workflows.search.telegram_sessions import load_telegram_proxy
from services.media_workflows.season_mappings import SeasonMapping


def notification_status(runtime):
    settings = runtime.notification_settings()
    enabled = "telegram" in (parse_notifier_types(settings) or ["telegram"])
    configured = all(str(getattr(settings, key, "") or "").strip() for key in ("TG_BOT_TOKEN", "TG_CHAT_ID"))
    if not enabled:
        state = "disabled"
    elif getattr(settings, "NOTIFIER_DRY_RUN", False):
        state = "dry_run"
    else:
        state = "ready" if configured else "unconfigured"
    return {"telegram": {"enabled": enabled, "configured": configured, "state": state}}


async def queue_test_notification(runtime, context, channel, request_key):
    async def command(tx):
        payload = {"kind": "media.notification.test", "channel": channel}
        source = await runtime.events.append_in(tx, "log.recorded", context=context, owner_key=LIBRARY_OWNER, payload={**payload, "message": "已请求测试通知"})
        event_id = await runtime.outbox.enqueue_in(tx, source_event_id=source["event_id"], owner_key=LIBRARY_OWNER, kind="notify", payload=payload)
        return 202, {"event_id": event_id, "state": "pending", "revision": 1}

    return await runtime.requests.execute(context.actor_key, "config.notification.test", request_key, {"channel": channel}, command)


class ChannelRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
    name: Annotated[str, Field(max_length=256)]
    enable: bool = True
    is_private: bool = False
    cloud_tags: list[str] = Field(default_factory=list, max_length=128)
    sort_order: int | None = None

    @field_validator("id", mode="before")
    @classmethod
    def string_id(cls, value):
        return str(value) if type(value) is int else value

    @field_validator("cloud_tags", mode="before")
    @classmethod
    def split_tags(cls, value):
        return [tag.strip() for tag in value.split(",") if tag.strip()] if isinstance(value, str) else value


class ChannelDocument(BaseModel):
    version: Literal["2.0"] = "2.0"
    channels: list[ChannelRecord] = Field(max_length=5000)
    exported_at: str | None = None
    exported_by: str | None = None


class MappingDocument(BaseModel):
    version: Literal["1.0"] = "1.0"
    exportTime: str | None = None
    mappings: list[SeasonMapping] = Field(max_length=1000)


def _channels(config):
    return [
        {
            "id": channel.channel_id,
            "name": channel.name,
            "enable": channel.enabled,
            "is_private": channel.access == "private",
            "cloud_tags": channel.cloud_tags,
            "sort_order": channel.priority,
        }
        for channel in sorted(config.search.tg.channels, key=lambda item: item.priority)
    ]


def _merge(existing, incoming, *, key, mode, skip_existing, ordered):
    if len({entry[key] for entry in incoming}) != len(incoming):
        raise MediaWorkflowError("VALIDATION_ERROR", "导入文件包含重复标识")
    accepted = {} if mode == "replace" else {entry[key]: entry for entry in existing}
    next_order = max((row["sort_order"] for row in accepted.values()), default=-1) + 1 if ordered else 0
    added, updated, skipped = [], [], []
    for index, entry in enumerate(incoming):
        identity = entry[key]
        if identity in accepted:
            if skip_existing:
                skipped.append(identity)
                continue
            if ordered:
                entry = {**entry, "sort_order": accepted[identity]["sort_order"]}
            updated.append(identity)
        else:
            added.append(identity)
            if ordered:
                order = entry.get("sort_order") if mode == "replace" else next_order
                entry = {**entry, "sort_order": index if order is None else order}
                next_order += 1
        accepted[identity] = entry
    return list(accepted.values()), {"added": added, "updated": updated, "skipped": skipped}


async def export_config(runtime, category, user):
    config = MediaConfig.model_validate((await runtime.config.get())["values"])
    stamp = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    if category == "channels":
        return {"version": "2.0", "exported_at": stamp, "exported_by": user, "channels": _channels(config)}
    return {"version": "1.0", "exportTime": stamp, "mappings": [item.model_dump() for item in config.season_mappings]}


async def import_config(runtime, category, body, request_key, actor):
    async def command(tx):
        current = await runtime.config.get(tx=tx)
        if body.expected_revision != current["revision"]:
            raise MediaWorkflowError("REVISION_CONFLICT", "配置已更新", details={"current_revision": current["revision"]})
        config = MediaConfig.model_validate(current["values"])
        if category == "channels":
            existing = _channels(config)
            records, changes = _merge(
                existing, [entry.model_dump() for entry in body.document.channels], key="id", mode=body.mode, skip_existing=body.skip_existing, ordered=True
            )
            patch = {
                "search": {
                    "tg": {
                        "channels": [
                            {
                                "channel_id": record["id"],
                                "name": record["name"],
                                "enabled": record["enable"],
                                "access": "private" if record["is_private"] else "public",
                                "cloud_tags": record["cloud_tags"],
                                "priority": record["sort_order"],
                            }
                            for record in records
                        ]
                    }
                }
            }
        else:
            existing = [entry.model_dump() for entry in config.season_mappings]
            records, changes = _merge(
                existing, [entry.model_dump() for entry in body.document.mappings], key="tmdb_id", mode=body.mode, skip_existing=False, ordered=False
            )
            patch = {"season_mappings": records}
        revision = body.expected_revision
        if records != existing:
            revision = (await runtime.config.update_in(tx, revision, patch, actor))["revision"]
        return 200, {"revision": revision, "total": len(records), **changes}

    return await runtime.requests.execute(actor, "config.import." + category, request_key, body.model_dump(mode="json"), command)


async def probe_proxy(runtime, *, detect):
    config = MediaConfig.model_validate((await runtime.config.get())["values"]).search.tg_private
    if not config.proxy.host or not config.proxy.port or (not detect and not config.proxy.enabled):
        return {"success": False, "code": "TELEGRAM_PROXY_UNAVAILABLE"}
    active = config.model_copy(update={"proxy": config.proxy.model_copy(update={"enabled": True})})
    proxy, credentials = await load_telegram_proxy(active, runtime.secrets, runtime.jobs.clock())
    schemes = (proxy.scheme, "http" if proxy.scheme == "socks5" else "socks5") if detect else (proxy.scheme,)
    for scheme in schemes:
        try:
            response = await runtime.http_get(
                "https://t.me/s/nf_share", proxy=proxy.model_copy(update={"scheme": scheme}), proxy_auth=credentials, timeout=8, max_bytes=1_048_576
            )
        except MediaWorkflowError:
            continue
        if response.is_success:
            return {"success": True, "protocol": scheme, "response_size": len(response.content)}
    return {"success": False, "code": "TELEGRAM_PROXY_UNAVAILABLE"}


async def probe_pansou(runtime):
    config = MediaConfig.model_validate((await runtime.config.get())["values"]).search.pansou
    if not config.base_url:
        return {"success": False, "code": "SEARCH_NOT_CONFIGURED"}
    try:
        response = await runtime.http_get(config.base_url.rstrip("/") + "/api/health", proxy=TelegramProxy(), timeout=10, max_bytes=131_072)
        if not response.is_success:
            return {"success": False, "code": "PANSOU_HTTP_ERROR"}
        data = response.json()
    except (MediaWorkflowError, ValueError):
        return {"success": False, "code": "PANSOU_HEALTH_UNAVAILABLE"}
    if not isinstance(data, dict) or data.get("status") != "ok":
        return {"success": False, "code": "PANSOU_HEALTH_UNAVAILABLE"}
    public = {key: data[key] for key in ("plugins_enabled", "auth_enabled") if type(data.get(key)) is bool}
    public.update({key: data[key] for key in ("plugin_count", "channels_count") if type(data.get(key)) is int and data[key] >= 0})
    return {"success": True, "status": "ok", **public}
