"""Use a persisted hotlist permit to ensure exactly one native subscription intent."""

import hashlib
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from application.usecases.subscription_entrypoints import (
    get_native_subscription_backend,
    iter_subscriptions,
    library_actor,
    subscription_payload,
)
from domain.media_workflows.errors import MediaWorkflowError


@dataclass
class NativePermit:
    chat_id: int
    list_key: str
    subject_id: str
    generation: str
    rules_version: int
    reserve: Callable[[dict, Callable[[dict], bool]], tuple[str | None, dict | None]]
    submitted: int = 0
    denied_reason: str | None = None


_permit: ContextVar[NativePermit | None] = ContextVar("hotlist_native_permit", default=None)


@contextmanager
def use_native_permit(permit: NativePermit) -> Iterator[NativePermit]:
    marker = _permit.set(permit)
    try:
        yield permit
    finally:
        _permit.reset(marker)


def command_key(permit: NativePermit, identity: str, body: dict) -> str:
    data = (
        identity,
        permit.chat_id,
        permit.list_key,
        permit.subject_id,
        permit.generation,
        permit.rules_version,
        body["tmdb_id"],
        body["media_type"],
        body["selection"],
        body["target"],
    )
    return "hotlist:" + hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def ensure_native(*, tmdb_id: int, media_type: str, title: str, season: int | None) -> tuple[bool, str]:
    permit = _permit.get()
    if permit is None:
        return False, "pending_missing"
    try:
        backend = get_native_subscription_backend()
        actor = library_actor("hotlist", str(permit.chat_id))
        selected = subscription_payload(tmdb_id, title or f"TMDB:{tmdb_id}", media_type, season)
        instance = backend.backend_instance_id
        target = {
            "target_version": 1,
            "instance_key": instance,
            "selected_seasons": selected["selection"]["seasons"],
            "media_type": media_type,
            "tmdb_id": tmdb_id,
            "payload": selected,
        }

        def matches(saved: dict) -> bool:
            payload = saved.get("payload")
            if saved.get("target_version") != 1 or saved.get("instance_key") != instance or not isinstance(payload, dict):
                return False
            if not isinstance(payload.get("target"), dict) or any(payload.get(name) != selected[name] for name in ("tmdb_id", "media_type", "selection")):
                return False
            # The original key binds the saved target to this chat, subject, generation and rules.
            return saved.get("command_key") == command_key(permit, instance, payload)

        reason, durable = permit.reserve(target, matches)
        if reason == "native_target_required":
            payload = {**selected, "target": await backend.default_target()}
            reason, durable = permit.reserve({**target, "payload": payload, "command_key": command_key(permit, instance, payload)}, matches)
        if reason not in {None, "native_replay"} or durable is None:
            permit.denied_reason = reason or "state_write_failed"
            return False, permit.denied_reason
        permit.submitted += int(reason is None)
        result = await backend.ensure(actor, durable["payload"], durable["command_key"])
        return True, "native_accepted" if result.get("created") or result.get("changed") else "already_subscribed"
    except MediaWorkflowError as exc:
        return False, f"native_failed:{exc.code}"


def _covers_hotlist_seasons(selection: dict, seasons: set[int], *, include_specials: bool) -> bool:
    """An empty hotlist season set requests every regular season, including future ones."""
    if selection["mode"] == "explicit" and (not seasons or not seasons.issubset(selection["seasons"])):
        return False
    if include_specials and not selection["include_specials"]:
        return False
    for season, bounds in selection.get("episode_ranges", {}).items():
        if seasons and int(season) not in seasons:
            continue
        if season == "0" and not include_specials:
            continue
        if bounds.get("min_episode") not in (None, 1) or bounds.get("max_episode") is not None or bounds.get("exclude_episodes"):
            return False
    return True


async def reconcile_native(permit: dict | None, chat_id: int) -> tuple[bool, str]:
    if permit is None or not permit.get("command_key"):
        return False, "create_budget_exhausted"
    try:
        backend = get_native_subscription_backend()
        if permit["instance_key"] != backend.backend_instance_id:
            return False, "create_budget_exhausted"
        actor = library_actor("hotlist", str(chat_id))
        payload = permit["payload"]
        expected = set(permit["selected_seasons"])
        include_specials = 0 in expected or payload["selection"]["include_specials"]
        async for row in iter_subscriptions(actor, backend=backend, media_type=permit["media_type"], lifecycle="active"):
            if row["tmdb_id"] != permit["tmdb_id"] or row["target"] != payload["target"] or row.get("variant", "default") != "default":
                continue
            if _covers_hotlist_seasons(row["selection"], expected, include_specials=include_specials):
                return True, "already_subscribed"
    except MediaWorkflowError as exc:
        return False, f"native_failed:{exc.code}"
    return False, "create_budget_exhausted"
