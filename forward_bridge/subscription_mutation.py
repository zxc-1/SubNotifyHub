from __future__ import annotations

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


_observation = ContextVar[MutationObservation | None]("subscription_mutation", default=None)


@contextmanager
def observe_subscription_mutations(authorize: Callable[[str, str, int], str | None]) -> Iterator[MutationObservation]:
    observation = MutationObservation(authorize)
    token = _observation.set(observation)
    try:
        yield observation
    finally:
        _observation.reset(token)


def before_subscription_mutation(action: str, media_type: str, tmdb_id: int) -> None:
    observation = _observation.get()
    if observation is None:
        return
    reason = observation.authorize(action, media_type, tmdb_id)
    if reason:
        observation.denied_reason = reason
        raise SubscriptionMutationDenied(reason)
    observation.submitted += 1
