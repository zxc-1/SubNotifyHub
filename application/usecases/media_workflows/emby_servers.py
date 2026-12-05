"""Behaviour settings for the single integration-configured Emby server and its webhook selection."""

import json
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import urlencode

from application.usecases.media_workflows.emby_deletions import SCAN_SKIPPED, deletion_key
from domain.events import NotificationJob, SourceEvent
from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.emby_remote import (
    DEFAULT_EVENTS,
    DELETE_EVENTS,
    proxy_fingerprint,
    server_identity,
    server_item,
    server_items,
    server_url,
    valid_id,
)
from services.media_workflows.stores.events import wall_time_ms

POLICY_FIELDS = ("notifications", "events", "aggregate_seconds", "delete_strm", "delete_cloud", "proxy_port")
DEFAULT_POLICY = {
    "notifications": True,
    "events": list(DEFAULT_EVENTS),
    "aggregate_seconds": 15,
    "delete_strm": False,
    "delete_cloud": False,
    "proxy_port": None,
}
DEFAULT_NAME = "Emby"
LABELS = {
    "library.new": "新入库",
    "playback.start": "开始播放",
    "playback.stop": "停止播放",
    "playback.pause": "暂停播放",
    "item.rate": "评分",
    "user.authenticated": "登录成功",
    "user.authenticationfailed": "登录失败",
}
_CURRENT = "SELECT * FROM mw_emby_servers WHERE retired=0"


@dataclass(frozen=True)
class EmbyEndpoint:
    """Connection details read from the integration settings on every use; never persisted natively."""

    url: str
    api_key: str

    @property
    def fingerprint(self) -> str:
        return sha256((self.url + "\n" + sha256(self.api_key.encode()).hexdigest()).encode()).hexdigest()


def _policy(row):
    return {**DEFAULT_POLICY, **(json.loads(row["policy_json"]) if row else {})}


def _check_revision(row, revision):
    if (row["revision"] if row else 0) != revision:
        raise MediaWorkflowError("REVISION_CONFLICT", "Emby 服务器配置已更新")


@dataclass(frozen=True)
class WebhookDecision:
    status: str
    content: NotificationJob | None = None
    job_id: str | None = None


class EmbyServers:
    def __init__(self, db, requests, settings):
        self.db, self.requests, self.settings = db, requests, settings

    def endpoint(self) -> EmbyEndpoint:
        current = self.settings()
        raw = str(getattr(current, "EMBY_BASE_URL", "") or "").strip()
        key = str(getattr(current, "EMBY_API_KEY", "") or "").strip()
        if not raw or not key:
            raise MediaWorkflowError("EMBY_UNCONFIGURED", "请先在集成设置中配置 Emby 地址和 API Key")
        return EmbyEndpoint(server_url(raw), key)

    def proxy_fingerprint(self, row) -> str:
        try:
            fingerprint = self.endpoint().fingerprint
        except MediaWorkflowError:
            fingerprint = ""
        return proxy_fingerprint(row, fingerprint)

    async def current(self, *, tx=None):
        return await (tx or self.db).fetchone(_CURRENT)

    async def row(self, server_id, *, tx=None):
        row = await (tx or self.db).fetchone(_CURRENT + " AND server_id=?", (server_id,))
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "Emby 服务器不存在")
        return row

    async def verified_endpoint(self, server_id) -> EmbyEndpoint:
        endpoint = self.endpoint()
        if await server_identity(endpoint.url, endpoint.api_key) != server_id:
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "Emby 服务器身份已改变")
        return endpoint

    async def get(self, *, tx=None):
        row = await self.current(tx=tx)
        instances = ()
        if row is not None:
            instances = await (tx or self.db).fetchall(
                "SELECT config_fingerprint FROM mw_emby_proxy_instances WHERE server_id=? AND stopped_at_ms IS NULL AND heartbeat_at_ms>?",
                (row["server_id"], wall_time_ms() - 90_000),
            )
        try:
            url, configured = self.endpoint().url, True
        except MediaWorkflowError:
            url, configured = "", False
        policy = _policy(row)
        fingerprint = self.proxy_fingerprint(row) if row else None
        running = bool(instances)
        current = any(instance["config_fingerprint"] == fingerprint for instance in instances)
        desired = bool(row and row["enabled"] and policy["proxy_port"])
        return {
            "server_id": row["server_id"] if row else None,
            "revision": row["revision"] if row else 0,
            "name": row["name"] if row else DEFAULT_NAME,
            "url": url,
            "configured": configured,
            "enabled": bool(row and row["enabled"]),
            **policy,
            "proxy_running": running,
            "restart_required": desired and not current or running and not current,
        }

    async def save(self, context, key, patch):
        """Bind the settings to the server the integration credentials reach; a new server retires the old binding."""
        args = (context.actor_key, "emby.update", key, patch)
        previous = await self.requests.replay(*args)
        if previous:
            return previous
        if any(value is None for field, value in patch.items() if field != "proxy_port"):
            raise MediaWorkflowError("VALIDATION_ERROR", "配置字段不可设为 null")
        _check_revision(await self.current(), patch["expected_revision"])
        endpoint = self.endpoint()
        server_id = await server_identity(endpoint.url, endpoint.api_key)

        async def store(tx):
            row = await self.current(tx=tx)
            _check_revision(row, patch["expected_revision"])
            if row is not None and row["server_id"] != server_id:
                await self._retire_in(tx, row["server_id"])
            await self._write_in(tx, server_id, row, patch)
            return 200, await self.get(tx=tx)

        return await self.requests.execute(*args, store)

    async def _retire_in(self, tx, server_id):
        # Observations prove item identity only on their own server, so they cannot follow the settings.
        await tx.execute("UPDATE mw_emby_servers SET enabled=0,retired=1,revision=revision+1 WHERE server_id=?", (server_id,))
        await tx.execute("DELETE FROM mw_emby_items WHERE server_id=?", (server_id,))

    async def _write_in(self, tx, server_id, row, patch):
        policy = {field: patch.get(field, value) for field, value in _policy(row).items()}
        name = patch.get("name", row["name"] if row else DEFAULT_NAME)
        enabled = bool(patch.get("enabled", bool(row and row["enabled"])))
        revision = (row["revision"] if row else 0) + 1
        await tx.execute(
            """INSERT INTO mw_emby_servers(server_id,name,enabled,policy_json,revision,retired) VALUES(?,?,?,?,?,0)
               ON CONFLICT(server_id) DO UPDATE SET name=excluded.name,enabled=excluded.enabled,policy_json=excluded.policy_json,
               revision=max(excluded.revision,mw_emby_servers.revision+1),retired=0""",
            (server_id, name, enabled, json.dumps({field: policy[field] for field in POLICY_FIELDS}), revision),
        )

    async def verify(self, context, key, revision):
        args = (context.actor_key, "emby.verify", key, {"expected_revision": revision})
        previous = await self.requests.replay(*args)
        if previous:
            return previous
        row = await self.current()
        _check_revision(row, revision)
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "尚未保存 Emby 服务器设置")
        await self.verified_endpoint(row["server_id"])

        async def confirmed(tx):
            _check_revision(await self.current(tx=tx), revision)
            return 200, await self.get(tx=tx)

        return await self.requests.execute(*args, confirmed)

    async def webhook(self, payload, *, deletions=None, on_known_server=None):
        server = payload.get("Server") or payload.get("server") or {}
        server_id = (server.get("Id") or server.get("id")) if isinstance(server, dict) else None
        row = await self.current()
        if row is None:
            return WebhookDecision("LEGACY")
        if not row["enabled"] or server_id and (not valid_id(server_id) or server_id != row["server_id"]):
            return WebhookDecision("UNKNOWN_SERVER")
        if on_known_server:
            on_known_server(payload)
        policy = _policy(row)
        event = str(payload.get("Event") or payload.get("event") or payload.get("NotificationType") or "").lower()
        item = payload.get("Item") or payload.get("item") or {}
        item_id = str((item.get("Id") if isinstance(item, dict) else None) or payload.get("ItemId") or "")
        if event in DELETE_EVENTS:
            return await self._deleted(row, policy, server_id, item_id, deletions)
        observe = event == "library.new" and bool(server_id) and (policy["delete_strm"] or policy["delete_cloud"])
        notify = policy["notifications"] and event in policy["events"]
        if not (observe or notify):
            return WebhookDecision("IGNORED")
        endpoint = await self.verified_endpoint(row["server_id"]) if observe else self.endpoint()
        details = await server_item(endpoint.url, endpoint.api_key, item_id) if valid_id(item_id) else None
        if observe and details:
            async with self.db.transaction() as tx:
                _check_revision(await self.row(row["server_id"], tx=tx), row["revision"])
                await self.observe_item_in(tx, row["server_id"], details)
        if not notify:
            return WebhookDecision("IGNORED")
        metadata = dict(item) if isinstance(item, dict) else {}
        metadata.update(details or {})
        return WebhookDecision("ACCEPTED", _notification(event, {**dict(row), **policy, "url": endpoint.url}, metadata, item_id, payload))

    @staticmethod
    async def _deleted(row, policy, server_id, item_id, deletions):
        if server_id and deletions and valid_id(item_id) and (policy["delete_strm"] or policy["delete_cloud"]):
            job_id = await deletions.enqueue(row, item_id)
            if job_id:
                return WebhookDecision("ACCEPTED", job_id=job_id)
        return WebhookDecision("IGNORED")

    async def observe_item_in(self, tx, server_id, item):
        item_id = str(item.get("Id") or "")
        if not valid_id(item_id):
            return False
        paths = {item.get("Path")} if isinstance(item.get("Path"), str) else set()
        paths.update(source["Path"] for source in item.get("MediaSources", []) if isinstance(source, dict) and isinstance(source.get("Path"), str))
        artifacts = {}
        for path in paths:
            row = await tx.fetchone(
                """SELECT a.artifact_id,a.revision FROM mw_artifacts a JOIN mw_operation_receipts r USING(operation_key)
                   WHERE a.absolute_path=? AND a.state='committed' AND r.state='confirmed'""",
                (path,),
            )
            if row:
                artifacts[row["artifact_id"]] = row["revision"]
        if len(artifacts) != 1:
            await tx.execute(
                """UPDATE mw_emby_items SET removed_at_ms=?,observation_revision=observation_revision+1
                   WHERE server_id=? AND item_id=? AND removed_at_ms IS NULL""",
                (wall_time_ms(), server_id, item_id),
            )
            return False
        artifact_id, revision = next(iter(artifacts.items()))
        changed = await tx.execute(
            """INSERT INTO mw_emby_items(server_id,item_id,artifact_id,artifact_revision) VALUES(?,?,?,?)
               ON CONFLICT(server_id,item_id) DO UPDATE SET artifact_id=excluded.artifact_id,artifact_revision=excluded.artifact_revision,
               observation_revision=mw_emby_items.observation_revision+1,removed_at_ms=NULL
               WHERE mw_emby_items.artifact_id<>excluded.artifact_id OR mw_emby_items.artifact_revision<>excluded.artifact_revision
                  OR mw_emby_items.removed_at_ms IS NOT NULL""",
            (server_id, item_id, artifact_id, revision),
        )
        if not changed:
            observed = await tx.fetchone("SELECT * FROM mw_emby_items WHERE server_id=? AND item_id=?", (server_id, item_id))
            key = deletion_key(server_id, item_id, observed)
            if await tx.fetchone("SELECT 1 FROM mw_jobs WHERE kind='emby.delete' AND dedupe_key=? AND error_code=?", (key, SCAN_SKIPPED)):
                await tx.execute("UPDATE mw_emby_items SET observation_revision=observation_revision+1 WHERE server_id=? AND item_id=?", (server_id, item_id))
        return True

    async def sync_items(self, *, expected_revision=None):
        row = await self.current()
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "尚未保存 Emby 服务器设置")
        if expected_revision is not None:
            _check_revision(row, expected_revision)
        if not row["enabled"]:
            raise MediaWorkflowError("INVALID_STATE", "Emby 服务器已停用")
        server_id = row["server_id"]
        endpoint = await self.verified_endpoint(server_id)
        items = await server_items(endpoint.url, endpoint.api_key)
        async with self.db.transaction() as tx:
            _check_revision(await self.row(server_id, tx=tx), row["revision"])
            observed = sum([await self.observe_item_in(tx, server_id, item) for item in items])
        return {"server_id": server_id, "scanned": len(items), "observed": observed}

    async def sync_enabled_items(self):
        row = await self.current()
        if row is None or not row["enabled"]:
            return []
        policy = _policy(row)
        if not (policy["delete_strm"] or policy["delete_cloud"]):
            return []
        try:
            return [await self.sync_items()]
        except MediaWorkflowError as exc:
            return [{"server_id": row["server_id"], "error_code": exc.code}]

    async def request_sync(self, context, key, revision):
        body = {"expected_revision": revision}
        previous = await self.requests.replay(context.actor_key, "emby.sync-items", key, body)
        if previous:
            return previous
        result = await self.sync_items(expected_revision=revision)

        async def completed(tx):
            _check_revision(await self.current(tx=tx), revision)
            return 200, result

        return await self.requests.execute(context.actor_key, "emby.sync-items", key, body, completed)


def _notification(event, server, item, item_id, payload):
    user = payload["User"] if isinstance(payload.get("User"), dict) else {}
    session = payload["Session"] if isinstance(payload.get("Session"), dict) else {}
    user_name = str(user.get("Name") or "")
    if not user_name and event == "user.authenticationfailed":
        user_name = str(
            payload.get("NotificationUsername") or payload.get("Username") or payload.get("username") or user.get("Username") or session.get("UserName") or ""
        )
    user_name = user_name or str(user.get("Id") or "")
    name = str(item.get("Name") or payload.get("Title") or item_id or "")
    device = str(session.get("DeviceName") or session.get("Client") or "")
    lines = [f"Emby · {server['name']} · {LABELS[event]}", name]
    if user_name:
        lines.append("用户：" + user_name)
    if device:
        lines.append("设备：" + device)
    if event.startswith("playback."):
        play = payload.get("PlaybackInfo") or session.get("PlayState")
        ticks = play.get("PositionTicks") if isinstance(play, dict) else None
        duration = item.get("RunTimeTicks")
        if type(ticks) is int and type(duration) is int and ticks >= 0 and duration > 0:
            lines.append(f"播放进度：{min(100, ticks * 100 // duration)}%")
    identity = [server["server_id"], event, item_id]
    if event != "library.new":
        identity.extend([str(user.get("Id") or user_name), str(payload.get("Date") or ""), device])
    scope = SourceEvent(event=event, raw={"Server": {"Id": server["server_id"]}})

    def number(field):
        value = item.get(field)
        return int(value) if str(value).isascii() and str(value).isdigit() and len(str(value)) < 10 else None

    return NotificationJob(
        text="\n".join(filter(None, lines)),
        event=event,
        source_event=scope,
        display_title=name,
        item_id=item_id or None,
        media_key="emby:" + sha256(json.dumps(identity).encode()).hexdigest(),
        media_type=item.get("Type"),
        series_name=item.get("SeriesName"),
        series_id=item.get("SeriesId"),
        season_number=number("ParentIndexNumber"),
        episode_number=number("IndexNumber"),
        library_id=str(payload.get("LibraryId") or ""),
        library_name=str(payload.get("LibraryName") or ""),
        episode_name=name,
        detail_url=server["url"] + "/web/index.html#!/item?" + urlencode({"id": item_id, "serverId": server["server_id"]}) if item_id else None,
        emby_aggregate_seconds=server["aggregate_seconds"],
    )
