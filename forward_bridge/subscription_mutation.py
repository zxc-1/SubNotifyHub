from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


class SubscriptionMutationDenied(RuntimeError):
    """The caller's configuration changed before the transport was invoked."""


@dataclass
class MutationObservation:
    authorize: Callable[[str, str, int], str | None]
    submitted: int = 0
    denied_reason: str = ""
    read_only: bool = False
    instance_key: str = ""
    target: dict | None = None


_observation = ContextVar[MutationObservation | None]("subscription_mutation", default=None)


@contextmanager
def observe_subscription_mutations(authorize: Callable[[str, str, int], str | None], *, read_only: bool = False) -> Iterator[MutationObservation]:
    observation = MutationObservation(authorize, read_only=read_only)
    token = _observation.set(observation)
    try:
        yield observation
    finally:
        _observation.reset(token)


def subscription_reconciliation_only() -> bool:
    observation = _observation.get()
    return bool(observation and observation.read_only)


def bind_subscription_target() -> None:
    from .mediahelp_instance import mediahelp_instance_key

    observation = _observation.get()
    if observation is not None:
        observation.instance_key = mediahelp_instance_key()


def bind_subscription_intent(media_type: str, tmdb_id: int, selected_seasons: list[int], *, season: int | None) -> None:
    from .mediahelp_instance import mediahelp_instance_key

    observation = _observation.get()
    if observation is not None:
        observation.target = {
            "target_version": 1,
            "instance_key": mediahelp_instance_key(),
            "media_type": media_type,
            "tmdb_id": tmdb_id,
            "selected_seasons": list(selected_seasons),
            "season": season,
        }


def subscription_mutation_target(media_type: str, tmdb_id: int) -> dict | None:
    observation = _observation.get()
    target = observation.target if observation else None
    if target and target.get("media_type") == media_type and target.get("tmdb_id") == tmdb_id:
        return copy.deepcopy(target)
    return None


def before_subscription_mutation(action: str, media_type: str, tmdb_id: int) -> None:
    from .mediahelp_instance import assert_mediahelp_target_current

    assert_mediahelp_target_current()
    observation = _observation.get()
    if observation is None:
        return
    reason = "create_budget_exhausted" if observation.read_only else observation.authorize(action, media_type, tmdb_id)
    if reason:
        observation.denied_reason = reason
        raise SubscriptionMutationDenied(reason)
    observation.submitted += 1
