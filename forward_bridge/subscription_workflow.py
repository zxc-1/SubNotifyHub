from __future__ import annotations

from typing import Any

import httpx

from core.metrics import metrics

from .catalog_resolver import CatalogResolver
from .config import get_enable_season_filter
from .mediahelp_subscription_gateway import MediaHelpSubscriptionGateway
from .models import ForwardSubscribePayload
from .payload_normalizer import PayloadNormalizer
from .sub_cache import confirm_sub_entry
from .subscription_coordination import subscription_guard
from .subscription_events import SubscriptionEvents
from .subscription_identity import SubscriptionStateUnavailable, entry_media_type, normalize_media_type, payload_media_type
from .subscription_mutation import SubscriptionMutationDenied
from .subscription_receipts import clear_state, confirm_subscription, load_state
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
        normalized = self._payload_normalizer.normalize(payload)
        resolved = await self._catalog_resolver.enrich_payload(normalized)
        strong_type = normalize_media_type(getattr(normalized, "type", ""))
        if strong_type:
            resolved = resolved.model_copy(update={"type": strong_type})

        try:
            tmdb_id = int(resolved.tmdbid)
        except (ValueError, TypeError):
            detail = f"invalid tmdbid: {resolved.tmdbid}"
            metrics.inc("forwardbridge_sub_create_failed")
            await self._events.emit_failure("invalid_tmdbid", resolved, tmdb_id=None, title=resolved.name or "", detail=detail)
            return False, detail

        media_type = payload_media_type(resolved)
        ctx_notify = _build_notify_context(resolved, media_type)
        try:
            async with subscription_guard(media_type, tmdb_id):
                entry = await self._state_repo.refresh_entry(tmdb_id, media_type)
                if entry:
                    if entry_media_type(entry) != media_type or not entry.get("uuid"):
                        raise SubscriptionStateUnavailable("identity_unavailable: verified type/UUID required")
                    return await self._handle_existing(resolved, tmdb_id=tmdb_id, media_type=media_type, entry=entry, ctx_notify=ctx_notify)
                if load_state(media_type, tmdb_id):
                    raise SubscriptionStateUnavailable("state_unavailable: uncertain creation; remote reconciliation required")
                return await self._handle_create(resolved, tmdb_id=tmdb_id, media_type=media_type, ctx_notify=ctx_notify)
        except SubscriptionMutationDenied as exc:
            return False, str(exc)
        except (SubscriptionStateUnavailable, httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError) as exc:
            detail = str(exc) if isinstance(exc, SubscriptionStateUnavailable) else f"state_unavailable: {exc}"
            metrics.inc("forwardbridge_sub_create_failed")
            await self._events.emit_failure(
                "create_failed", resolved, tmdb_id=tmdb_id, title=resolved.name or "", media_type=media_type, detail=detail, reason="state_unavailable"
            )
            return False, detail

    async def _handle_existing(
        self,
        payload: ForwardSubscribePayload,
        *,
        tmdb_id: int,
        media_type: str,
        entry: dict[str, Any],
        ctx_notify: dict[str, Any],
    ) -> tuple[bool, str]:
        title = entry.get("name") or payload.name or ""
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
            return True, "already subscribed"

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
            return True, "already subscribed (all seasons)"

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
            return True, "already subscribed (all seasons)"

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
            return True, "already subscribed this season"

        new_seasons = sorted(set(seasons_int + [season_int]))
        if entry.get("receipt_only"):
            raise SubscriptionStateUnavailable("state_unavailable: complete remote params required before PUT")
        ok, detail = await self._gateway.update_seasons(tmdb_id, new_seasons, media_type=media_type, entry=entry, ctx_notify=ctx_notify)
        if not ok:
            metrics.inc("forwardbridge_sub_create_failed")
            return ok, detail

        sub_uuid = entry.get("uuid") or (entry.get("raw") or {}).get("uuid")
        if sub_uuid:
            execute_ok, execute_detail = await self._gateway.execute_subscription(str(sub_uuid))
            if not execute_ok:
                failure_detail = execute_detail or "execute subscription failed"
                metrics.inc("forwardbridge_sub_create_failed")
                await self._events.emit_failure(
                    "create_failed",
                    payload,
                    tmdb_id=tmdb_id,
                    title=title,
                    season=payload.season,
                    selected_seasons=new_seasons,
                    reason="execute_failed",
                    detail=failure_detail,
                    media_type=media_type,
                )
                return False, failure_detail

        await self._events.emit_success(
            "updated_seasons",
            payload,
            tmdb_id=tmdb_id,
            title=title,
            selected_seasons=new_seasons,
            media_type=media_type,
        )
        return ok, detail

    async def _handle_create(
        self,
        payload: ForwardSubscribePayload,
        *,
        tmdb_id: int,
        media_type: str,
        ctx_notify: dict[str, Any],
    ) -> tuple[bool, str]:
        selected_seasons = _selected_seasons_for_create(payload, media_type)
        state, detail, fields = await self._gateway.create_subscription(
            payload,
            tmdb_id=tmdb_id,
            media_type=media_type,
            selected_seasons=selected_seasons,
            ctx_notify=ctx_notify,
        )

        if state == "created":
            uuid = fields.get("uuid")
            entry = None
            if not uuid:
                entry = await self._state_repo.refresh_entry(tmdb_id, media_type)
                uuid = (entry or {}).get("uuid")
                if entry and isinstance(uuid, str) and uuid.strip():
                    confirm_subscription(media_type, tmdb_id, uuid, entry.get("selected_seasons") or [])
                    return await self._handle_existing(
                        payload,
                        tmdb_id=tmdb_id,
                        media_type=media_type,
                        entry=entry,
                        ctx_notify=ctx_notify,
                    )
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
            return True, detail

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
            return False, failure_detail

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
        return False, detail


def build_default_subscription_workflow() -> SubscriptionWorkflow:
    return SubscriptionWorkflow(
        payload_normalizer=PayloadNormalizer(),
        catalog_resolver=CatalogResolver(),
        state_repo=SubscriptionStateRepo(),
        gateway=MediaHelpSubscriptionGateway(),
        events=SubscriptionEvents(),
    )
