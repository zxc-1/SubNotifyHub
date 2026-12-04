from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

import httpx

from core.metrics import metrics

from .catalog_resolver import CatalogResolver
from .config import get_enable_season_filter
from .mediahelp_instance import assert_mediahelp_target_current, mediahelp_target
from .mediahelp_subscription_gateway import MediaHelpSubscriptionGateway
from .models import ForwardSubscribePayload
from .payload_normalizer import PayloadNormalizer
from .sub_cache import confirm_sub_entry
from .subscription_coordination import subscription_guard
from .subscription_events import SubscriptionEvents
from .subscription_identity import SubscriptionStateUnavailable, entry_media_type, normalize_media_type, payload_media_type
from .subscription_mutation import SubscriptionMutationDenied, bind_subscription_intent, bind_subscription_target, subscription_reconciliation_only
from .subscription_receipts import clear_state, complete_execution, confirm_subscription, load_state, params_match_entry
from .subscription_state_repo import SubscriptionStateRepo
from .subscriptions_core import (
    _parse_selected_seasons,
)


def _build_notify_context(payload: ForwardSubscribePayload, media_type: str) -> dict[str, Any]:
    return {
        "year": getattr(payload, "year", None),
        "source_tag": getattr(payload, "source_tag", None),
        "source_label": getattr(payload, "source_label", None),
        "source_value": getattr(payload, "source_value", None),
        "media_type": media_type,
    }


def _selected_seasons_for_create(payload: ForwardSubscribePayload, media_type: str) -> list[int]:
    if get_enable_season_filter() and payload.season is not None and media_type == "tv":
        return [int(payload.season)]
    return []


def _season_target_entry(entry: dict[str, Any], payload: ForwardSubscribePayload, media_type: str) -> dict[str, Any]:
    """Pick the remote subscription record that can receive the requested season."""
    records = entry.get("subscriptions") or []
    if len(records) > 1 and media_type == "tv" and payload.season is not None and get_enable_season_filter():
        for record in records:
            is_all, seasons = _parse_selected_seasons(record.get("selected_seasons"))
            if record.get("uuid") and (is_all or payload.season in seasons):
                return record
        raise SubscriptionStateUnavailable("identity_unavailable: multiple remote subscriptions could receive this season")
    return entry


def _confirmed_remote_uuid(target: dict, entry: dict | None) -> str | None:
    media_type, tmdb_id = target["media_type"], target["tmdb_id"]
    pending = load_state(media_type, tmdb_id)
    if pending and pending.get("execute_pending"):
        return None
    records = (entry.get("subscriptions") or [entry]) if entry else []
    valid = []
    for record in records:
        if not isinstance(record, dict) or entry_media_type(record) != media_type:
            continue
        uuid = record.get("uuid")
        if not isinstance(uuid, str) or not uuid.strip():
            continue
        if record.get("tmdb_id") != tmdb_id:
            continue
        valid.append(record)
    if pending and pending.get("params_digest") and not any(params_match_entry(pending, record) for record in valid):
        return None
    for record in valid:
        if media_type != "tv":
            return record["uuid"]
        params = record["raw"].get("params") or {}
        seasons = params.get("selected_seasons")
        if not isinstance(seasons, list) or any(type(value) is not int or value < 0 for value in seasons):
            continue
        wanted = target["selected_seasons"]
        if not seasons or (wanted and set(wanted).issubset(seasons)):
            return record["uuid"]
    return None


async def reconcile_subscription_target(target: dict | None) -> tuple[bool, str]:
    """Confirm a persisted send target using remote facts; never resolve or mutate."""
    if target is None:
        return False, "create_budget_exhausted"
    try:
        with mediahelp_target(expected_instance_key=target["instance_key"]):
            async with subscription_guard(target["media_type"], target["tmdb_id"]):
                entry = await SubscriptionStateRepo().refresh_remote_entry(target["tmdb_id"], target["media_type"])
                assert_mediahelp_target_current()
                if _confirmed_remote_uuid(target, entry):
                    return True, "already subscribed (remote reconciliation)"
    except (SubscriptionStateUnavailable, httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError):
        pass
    return False, "create_budget_exhausted"


@dataclass(frozen=True, slots=True)
class LegacyEnsureReceipt:
    ok: bool
    detail: str
    uuid: str | None = None
    created: bool = False
    changed: bool = False


class SubscriptionWorkflow:
    def __init__(
        self,
        *,
        payload_normalizer: PayloadNormalizer,
        catalog_resolver: CatalogResolver,
        state_repo: SubscriptionStateRepo,
        gateway: MediaHelpSubscriptionGateway,
        events: SubscriptionEvents,
    ) -> None:
        self._payload_normalizer = payload_normalizer
        self._catalog_resolver = catalog_resolver
        self._state_repo = state_repo
        self._gateway = gateway
        self._events = events

    async def ensure_subscription(self, payload: ForwardSubscribePayload) -> tuple[bool, str]:
        result = await self.ensure_with_receipt(payload)
        return result.ok, result.detail

    async def ensure_with_receipt(self, payload: ForwardSubscribePayload, *, expected_uuid: str | None = None) -> LegacyEnsureReceipt:
        try:
            with mediahelp_target():
                bind_subscription_target()
                result = await self._ensure_subscription(payload, expected_uuid=expected_uuid)
                assert_mediahelp_target_current()
                return result
        except SubscriptionStateUnavailable as exc:
            return LegacyEnsureReceipt(False, str(exc))

    async def _ensure_subscription(self, payload: ForwardSubscribePayload, *, expected_uuid: str | None) -> LegacyEnsureReceipt:
        normalized = self._payload_normalizer.normalize(payload)
        resolved = await self._catalog_resolver.enrich_payload(normalized)
        assert_mediahelp_target_current()
        strong_type = normalize_media_type(getattr(normalized, "type", ""))
        if strong_type:
            resolved = resolved.model_copy(update={"type": strong_type})

        try:
            tmdb_id = int(resolved.tmdbid)
        except (ValueError, TypeError):
            detail = f"invalid tmdbid: {resolved.tmdbid}"
            metrics.inc("forwardbridge_sub_create_failed")
            await self._events.emit_failure("invalid_tmdbid", resolved, tmdb_id=None, title=resolved.name or "", detail=detail)
            return LegacyEnsureReceipt(False, detail)

        media_type = payload_media_type(resolved)
        ctx_notify = _build_notify_context(resolved, media_type)
        try:
            async with subscription_guard(media_type, tmdb_id):
                if subscription_reconciliation_only():
                    entry = await self._state_repo.refresh_remote_entry(tmdb_id, media_type)
                    return self._reconcile_read_only(resolved, tmdb_id=tmdb_id, media_type=media_type, entry=entry)
                entry = await self._state_repo.refresh_entry(tmdb_id, media_type)
                if expected_uuid:
                    records = (entry.get("subscriptions") or [entry]) if entry else []
                    entry = next((record for record in records if record.get("uuid") == expected_uuid), None)
                    if entry is None:
                        raise SubscriptionStateUnavailable("identity_unavailable: previously selected subscription disappeared")
                if entry:
                    if entry_media_type(entry) != media_type or not entry.get("uuid"):
                        raise SubscriptionStateUnavailable("identity_unavailable: verified type/UUID required")
                    return await self._handle_existing(resolved, tmdb_id=tmdb_id, media_type=media_type, entry=entry, ctx_notify=ctx_notify)
                if load_state(media_type, tmdb_id):
                    raise SubscriptionStateUnavailable("state_unavailable: uncertain creation; remote reconciliation required")
                return await self._handle_create(resolved, tmdb_id=tmdb_id, media_type=media_type, ctx_notify=ctx_notify)
        except SubscriptionMutationDenied as exc:
            return LegacyEnsureReceipt(False, str(exc))
        except (SubscriptionStateUnavailable, httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError) as exc:
            detail = str(exc) if isinstance(exc, SubscriptionStateUnavailable) else f"state_unavailable: {exc}"
            metrics.inc("forwardbridge_sub_create_failed")
            await self._events.emit_failure(
                "create_failed", resolved, tmdb_id=tmdb_id, title=resolved.name or "", media_type=media_type, detail=detail, reason="state_unavailable"
            )
            return LegacyEnsureReceipt(False, detail)

    def _reconcile_read_only(self, payload, *, tmdb_id, media_type, entry):
        target = {"media_type": media_type, "tmdb_id": tmdb_id, "selected_seasons": [int(payload.season)] if payload.season is not None else []}
        uuid = _confirmed_remote_uuid(target, entry)
        return LegacyEnsureReceipt(True, "already subscribed (remote reconciliation)", uuid) if uuid else LegacyEnsureReceipt(False, "create_budget_exhausted")

    async def _handle_existing(
        self,
        payload: ForwardSubscribePayload,
        *,
        tmdb_id: int,
        media_type: str,
        entry: dict[str, Any],
        ctx_notify: dict[str, Any],
    ) -> LegacyEnsureReceipt:
        entry = _season_target_entry(entry, payload, media_type)
        title = entry.get("name") or payload.name or ""
        pending = load_state(media_type, tmdb_id)
        if pending and pending.get("execute_pending"):
            result = await self._execute_updated_seasons(
                payload,
                tmdb_id=tmdb_id,
                media_type=media_type,
                uuid=pending["uuid"],
                seasons=pending["selected_seasons"],
                title=title,
            )
            if not result.ok:
                return result
            if payload.season is None or int(payload.season) in pending["selected_seasons"]:
                return result
        if (not get_enable_season_filter()) or media_type != "tv" or payload.season is None:
            await self._events.emit_success(
                "already_subscribed",
                payload,
                tmdb_id=tmdb_id,
                title=title,
                reason="not_season_mode_or_not_tv",
                media_type=media_type,
            )
            metrics.inc("forwardbridge_sub_create")
            return LegacyEnsureReceipt(True, "already subscribed", entry["uuid"])

        is_all, seasons_int = _parse_selected_seasons(entry.get("selected_seasons"))
        if is_all:
            await self._events.emit_success(
                "already_subscribed",
                payload,
                tmdb_id=tmdb_id,
                title=title,
                reason="all_seasons",
                media_type=media_type,
            )
            metrics.inc("forwardbridge_sub_create")
            return LegacyEnsureReceipt(True, "already subscribed (all seasons)", entry["uuid"])

        if not seasons_int:
            await self._events.emit_success(
                "already_subscribed",
                payload,
                tmdb_id=tmdb_id,
                title=title,
                reason="all_seasons_parse_empty",
                media_type=media_type,
            )
            metrics.inc("forwardbridge_sub_create")
            return LegacyEnsureReceipt(True, "already subscribed (all seasons)", entry["uuid"])

        season_int = int(payload.season)
        if season_int in set(seasons_int):
            await self._events.emit_success(
                "already_subscribed",
                payload,
                tmdb_id=tmdb_id,
                title=title,
                season=season_int,
                reason="season_already_in_list",
                media_type=media_type,
            )
            metrics.inc("forwardbridge_sub_create")
            return LegacyEnsureReceipt(True, "already subscribed this season", entry["uuid"])

        new_seasons = sorted(set(seasons_int + [season_int]))
        if entry.get("receipt_only"):
            raise SubscriptionStateUnavailable("state_unavailable: complete remote params required before PUT")
        bind_subscription_intent(media_type, tmdb_id, new_seasons, season=payload.season)
        ok, detail = await self._gateway.update_seasons(tmdb_id, new_seasons, media_type=media_type, entry=entry, ctx_notify=ctx_notify, execute_pending=True)
        if not ok:
            metrics.inc("forwardbridge_sub_create_failed")
            return LegacyEnsureReceipt(False, detail)

        return await self._execute_updated_seasons(
            payload, tmdb_id=tmdb_id, media_type=media_type, uuid=str(entry["uuid"]), seasons=new_seasons, title=title, detail=detail
        )

    async def _execute_updated_seasons(
        self,
        payload: ForwardSubscribePayload,
        *,
        tmdb_id: int,
        media_type: str,
        uuid: str,
        seasons: list[int],
        title: str,
        detail: str = "updated seasons and executed",
    ) -> LegacyEnsureReceipt:
        execute_ok, execute_detail = await self._gateway.execute_subscription(uuid)
        assert_mediahelp_target_current()
        if not execute_ok:
            failure_detail = execute_detail or "execute subscription failed"
            metrics.inc("forwardbridge_sub_create_failed")
            await self._events.emit_failure(
                "create_failed",
                payload,
                tmdb_id=tmdb_id,
                title=title,
                season=payload.season,
                selected_seasons=seasons,
                reason="execute_failed",
                detail=failure_detail,
                media_type=media_type,
            )
            return LegacyEnsureReceipt(False, failure_detail)

        complete_execution(media_type, tmdb_id, uuid)
        await self._events.emit_success(
            "updated_seasons",
            payload,
            tmdb_id=tmdb_id,
            title=title,
            selected_seasons=seasons,
            media_type=media_type,
        )
        return LegacyEnsureReceipt(True, detail, uuid, changed=True)

    async def _handle_create(
        self,
        payload: ForwardSubscribePayload,
        *,
        tmdb_id: int,
        media_type: str,
        ctx_notify: dict[str, Any],
    ) -> LegacyEnsureReceipt:
        selected_seasons = _selected_seasons_for_create(payload, media_type)
        bind_subscription_intent(media_type, tmdb_id, selected_seasons, season=payload.season)
        state, detail, fields = await self._gateway.create_subscription(
            payload,
            tmdb_id=tmdb_id,
            media_type=media_type,
            selected_seasons=selected_seasons,
            ctx_notify=ctx_notify,
        )
        assert_mediahelp_target_current()

        if state == "created":
            uuid = fields.get("uuid")
            entry = None
            if not uuid:
                entry = await self._state_repo.refresh_entry(tmdb_id, media_type)
                uuid = (entry or {}).get("uuid")
                if entry and isinstance(uuid, str) and uuid.strip():
                    confirm_subscription(media_type, tmdb_id, uuid, entry.get("selected_seasons") or [])
                    result = await self._handle_existing(
                        payload,
                        tmdb_id=tmdb_id,
                        media_type=media_type,
                        entry=entry,
                        ctx_notify=ctx_notify,
                    )
                    return replace(result, created=True, changed=True) if result.ok else result
            if not isinstance(uuid, str) or not uuid.strip():
                raise SubscriptionStateUnavailable("state_unavailable: uncertain create response has no verified UUID")
            confirm_subscription(media_type, tmdb_id, uuid, selected_seasons)
            confirm_sub_entry(
                tmdb_id,
                media_type,
                entry
                or {
                    "uuid": uuid,
                    "name": fields.get("title") or payload.name or "",
                    "selected_seasons": selected_seasons,
                    "receipt_only": True,
                    "raw": {},
                },
            )
            event_fields = {key: value for key, value in fields.items() if key != "uuid"}
            await self._events.emit_success("created", payload, tmdb_id=tmdb_id, media_type=media_type, **event_fields)
            return LegacyEnsureReceipt(True, detail, uuid, created=True, changed=True)

        if state == "exists":
            refresh_error: Exception | None = None
            try:
                refreshed_entry = await self._state_repo.refresh_entry(tmdb_id, media_type)
            except Exception as exc:
                refresh_error = exc
                refreshed_entry = None
            if refreshed_entry:
                return await self._handle_existing(
                    payload,
                    tmdb_id=tmdb_id,
                    media_type=media_type,
                    entry=refreshed_entry,
                    ctx_notify=ctx_notify,
                )

            failure_detail = fields.get("detail") or detail or "remote subscription exists but local state is unavailable"
            if refresh_error is not None:
                failure_detail = f"{failure_detail}; refresh failed: {refresh_error}"
            metrics.inc("forwardbridge_sub_create_failed")
            await self._events.emit_failure(
                "create_failed",
                payload,
                tmdb_id=tmdb_id,
                title=fields.get("title") or payload.name or "",
                season=payload.season,
                media_type=media_type,
                selected_seasons=selected_seasons,
                reason="remote_exists_state_unavailable",
                detail=failure_detail,
            )
            return LegacyEnsureReceipt(False, failure_detail)

        if fields.get("definitely_rejected"):
            clear_state(media_type, tmdb_id)
        metrics.inc("forwardbridge_sub_create_failed")
        await self._events.emit_failure(
            "create_failed",
            payload,
            tmdb_id=tmdb_id,
            title=fields.get("title") or payload.name or "",
            season=payload.season,
            media_type=media_type,
            detail=fields.get("detail") or detail,
        )
        return LegacyEnsureReceipt(False, detail)


def build_default_subscription_workflow() -> SubscriptionWorkflow:
    return SubscriptionWorkflow(
        payload_normalizer=PayloadNormalizer(),
        catalog_resolver=CatalogResolver(),
        state_repo=SubscriptionStateRepo(),
        gateway=MediaHelpSubscriptionGateway(),
        events=SubscriptionEvents(),
    )
