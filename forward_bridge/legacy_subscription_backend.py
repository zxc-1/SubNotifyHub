"""Expose the legacy subscription workflow using verified remote UUIDs."""

from contextlib import asynccontextmanager, contextmanager

from application.usecases.media_workflows.subscriptions import require_subscription_scope
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import MediaActor
from forward_bridge.mediahelp_instance import mediahelp_instance_key, mediahelp_target
from forward_bridge.mh_api import mh_get_defaults
from forward_bridge.models import ForwardSubscribePayload
from forward_bridge.notify_ctx import reset_notify_ctx, set_notify_ctx
from forward_bridge.sub_cache import refresh_sub_cache_strict
from forward_bridge.sub_ops import delete_subscription_locked, update_seasons_locked
from forward_bridge.subscription_coordination import subscription_guard
from forward_bridge.subscription_identity import SubscriptionStateUnavailable
from forward_bridge.subscription_receipts import load_state
from forward_bridge.subscription_state_repo import SubscriptionStateRepo
from forward_bridge.subscriptions_core import mh_execute_subscription
from forward_bridge.subscriptions_tasks import ensure_legacy_with_receipt
from services.media_workflows.subscriptions.selection import normalize_selection


@contextmanager
def _legacy_operation(actor, context=None):
    require_subscription_scope(actor)
    if context is not None and context.actor_key != actor.key:
        raise MediaWorkflowError("NOT_FOUND", "订阅上下文不属于当前调用方")
    try:
        with mediahelp_target(expected_instance_key=context.backend_instance_id if context else None, require_selected=True):
            yield
    except SubscriptionStateUnavailable as exc:
        raise MediaWorkflowError("MEDIAHELP_UNAVAILABLE", str(exc)) from exc


async def _records():
    snapshot = await refresh_sub_cache_strict()
    rows = {}
    for group in snapshot.values():
        for record in group.get("subscriptions") or [group]:
            uid = record.get("uuid")
            if not isinstance(uid, str) or not uid.strip() or record.get("media_type") not in {"movie", "tv"}:
                raise SubscriptionStateUnavailable("identity_unavailable: missing remote UUID or media type")
            if uid in rows:
                raise SubscriptionStateUnavailable("identity_unavailable: duplicate remote subscription UUID")
            rows[uid] = record
    return rows


def _view(record):
    seasons = record["selected_seasons"]
    raw = record["raw"]
    info = raw.get("subscription_info") or {}
    return {
        "subscription_id": record["uuid"],
        "media_type": record["media_type"],
        "tmdb_id": record["tmdb_id"],
        "title": record["name"],
        "year": record["year"],
        "schedule": {"cron": record["cron"]},
        "selection": {
            "mode": "explicit" if seasons else "all",
            "seasons": seasons,
            "include_specials": record["media_type"] == "tv" and (not seasons or 0 in seasons),
        },
        "revision": info.get("revision", raw.get("revision")),
        "lifecycle": info.get("lifecycle", raw.get("lifecycle")),
    }


def _not_found():
    return MediaWorkflowError("NOT_FOUND", "MediaHelp 订阅不存在")


@asynccontextmanager
async def _locked_record(actor, uid, revision, context):
    with _legacy_operation(actor, context):
        initial = (await _records()).get(uid)
        if initial is None:
            raise _not_found()
        kind, number = initial["media_type"], initial["tmdb_id"]
        async with subscription_guard(kind, number):
            group = await SubscriptionStateRepo().refresh_entry(number, kind)
            if group and group.get("receipt_only"):
                raise SubscriptionStateUnavailable("state_unavailable: current remote UUID is not verified")
            records = (group.get("subscriptions") or [group]) if group else []
            record = next((row for row in records if row.get("uuid") == uid), None)
            if record is None:
                raise _not_found()
            state = load_state(kind, number)
            if state and (state.get("execute_pending") or state.get("state") != "confirmed"):
                raise SubscriptionStateUnavailable("state_unavailable: previous remote subscription command needs reconciliation")
            current = _view(record)["revision"]
            if current is not None and revision is not None and current != revision:
                raise MediaWorkflowError("REVISION_CONFLICT", "MediaHelp 订阅已更新")
            yield record


def _legacy_selection(kind, selection):
    normalized = normalize_selection(kind, selection)
    if normalized.get("episode_ranges"):
        raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "MediaHelp 的选季接口仅支持整季")
    return normalized["seasons"]


class LegacySubscriptionBackend:
    @property
    def backend_instance_id(self) -> str:
        return mediahelp_instance_key()

    async def capabilities(self) -> dict:
        return {"backend_instance_id": self.backend_instance_id, "subscription_backend": "mediahelp"}

    async def ensure(self, actor: MediaActor, payload: dict, key: str, *, context=None) -> dict:
        with _legacy_operation(actor, context):
            seasons = _legacy_selection(payload["media_type"], payload.get("selection") or {})
            uid = None
            created = changed = False
            for season in seasons or [None]:
                entry = ForwardSubscribePayload(
                    tmdbid=str(payload["tmdb_id"]),
                    name=payload.get("title"),
                    type=payload["media_type"],
                    year=str(payload["year"]) if payload.get("year") else None,
                    season=season,
                )
                receipt = await ensure_legacy_with_receipt(entry, expected_uuid=uid)
                if not receipt.ok or not receipt.uuid:
                    raise MediaWorkflowError("MEDIAHELP_UNAVAILABLE", receipt.detail or "MediaHelp 订阅请求失败")
                uid = receipt.uuid
                created = created or receipt.created
                changed = changed or receipt.changed
            return {"subscription_id": uid, "created": created, "changed": changed, "job_receipt": None, "backend_instance_id": self.backend_instance_id}

    async def list(self, actor: MediaActor, *, media_type=None, lifecycle=None, title=None, cursor=None, limit=50) -> dict:
        with _legacy_operation(actor):
            if type(limit) is not int or not 1 <= limit <= 200:
                raise MediaWorkflowError("VALIDATION_ERROR", "分页大小应为 1 至 200")
            rows = sorted((_view(record) for record in (await _records()).values()), key=lambda row: row["subscription_id"])
            matches = [
                row
                for row in rows
                if (not media_type or row["media_type"] == media_type)
                and (not lifecycle or row["lifecycle"] == lifecycle)
                and (not title or title.casefold() in row["title"].casefold())
            ]
            remaining = [row for row in matches if cursor is None or row["subscription_id"] > cursor]
            return {
                "items": remaining[:limit],
                "next_cursor": remaining[limit - 1]["subscription_id"] if len(remaining) > limit else None,
                "total": len(matches),
            }

    async def get(self, actor: MediaActor, subscription_id: str) -> dict:
        with _legacy_operation(actor):
            row = (await _records()).get(subscription_id)
            if row is None:
                raise _not_found()
            return _view(row)

    async def update_selection(self, actor: MediaActor, subscription_id: str, revision: int, selection: dict, key: str, *, context=None) -> dict:
        async with _locked_record(actor, subscription_id, revision, context) as row:
            seasons = _legacy_selection(row["media_type"], selection)
            if seasons == row["selected_seasons"]:
                return {"subscription_id": subscription_id, "changed": False}
            ok, detail = await update_seasons_locked(row["tmdb_id"], seasons, media_type=row["media_type"], entry=row)
            if not ok:
                raise MediaWorkflowError("MEDIAHELP_UNAVAILABLE", detail or "MediaHelp 选季更新失败")
            return {"subscription_id": subscription_id, "changed": True}

    async def run(self, actor: MediaActor, subscription_id: str, revision: int, key: str, *, context=None) -> dict:
        async with _locked_record(actor, subscription_id, revision, context):
            ok, detail = await mh_execute_subscription(subscription_id)
            if not ok:
                raise MediaWorkflowError("MEDIAHELP_UNAVAILABLE", detail or "MediaHelp 执行请求失败")
            return {"subscription_id": subscription_id, "state": "accepted"}

    async def pause(self, actor: MediaActor, subscription_id: str, revision: int, key: str, *, context=None) -> dict:
        with _legacy_operation(actor, context):
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "旧订阅协议未提供暂停操作")

    async def archive(self, actor: MediaActor, subscription_id: str, revision: int, key: str, *, context=None) -> dict:
        async with _locked_record(actor, subscription_id, revision, context) as row:
            ok, detail = await delete_subscription_locked(row["tmdb_id"], media_type=row["media_type"], entry=row)
            if not ok:
                raise MediaWorkflowError("MEDIAHELP_UNAVAILABLE", detail or "MediaHelp 取消订阅失败")
            return {"subscription_id": subscription_id, "changed": True}

    async def add_source(self, actor: MediaActor, subscription_id: str, revision: int, url: str, password: str | None, key: str, *, context=None) -> dict:
        from integrations.share115 import build_share_url, parse_share_url
        from tg_bot.features.share.share_mh import _update_subscription_and_add_link_locked

        async with _locked_record(actor, subscription_id, revision, context) as row:
            link = url.strip()
            if not link:
                raise MediaWorkflowError("VALIDATION_ERROR", "来源地址不能为空")
            if password:
                share_code, _ = parse_share_url(link)
                if not share_code:
                    raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "旧订阅协议仅支持为 115 来源单独传递提取码")
                link = build_share_url(share_code, password, "115.com")
            token = set_notify_ctx({"source_tag": "分享链接"})
            try:
                ok, detail = await _update_subscription_and_add_link_locked(row["tmdb_id"], link, media_type=row["media_type"], verified_entry=row)
            finally:
                reset_notify_ctx(token)
            if not ok:
                raise MediaWorkflowError("MEDIAHELP_UNAVAILABLE", detail or "MediaHelp 来源追加失败")
            return {
                "subscription_id": subscription_id,
                "changed": detail.startswith("ok_updated"),
                "execution": "accepted" if "_but_execute_" not in detail else "unconfirmed",
            }

    async def defaults(self, actor: MediaActor) -> dict:
        with _legacy_operation(actor):
            return await mh_get_defaults()
