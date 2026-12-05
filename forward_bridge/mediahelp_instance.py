"""Stable, non-secret identity for the configured MediaHelp endpoint."""

from __future__ import annotations

import hashlib
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from . import config


@dataclass(frozen=True)
class MediaHelpTarget:
    base_url: str
    instance_key: str
    require_selected: bool = False


_target = ContextVar[MediaHelpTarget | None]("mediahelp_target", default=None)


def mediahelp_instance_key(base_url: str | None = None) -> str:
    """Hash the endpoint, preserving deployment paths and ignoring a trailing slash."""
    if base_url is None and (target := _target.get()) is not None:
        return target.instance_key
    base = config.get_mediahelp_base() if base_url is None else base_url
    parsed = urlsplit(str(base or "").strip().rstrip("/"))
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    port = parsed.port
    if port is not None and (scheme, port) not in {("http", 80), ("https", 443)}:
        host = f"{host}:{port}"
    credentials = parsed.netloc.rsplit("@", 1)[0] + "@" if "@" in parsed.netloc else ""
    canonical = urlunsplit((scheme, credentials + host, parsed.path.rstrip("/"), parsed.query, ""))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def mediahelp_target_base(fallback: str | None = None) -> str:
    target = _target.get()
    return target.base_url if target else (config.get_mediahelp_base() if fallback is None else fallback)


def assert_mediahelp_target_current() -> None:
    from .subscription_identity import SubscriptionStateUnavailable

    target = _target.get()
    if target and target.require_selected:
        from application.usecases.subscription_entrypoints import native_selected

        if native_selected():
            raise SubscriptionStateUnavailable("state_unavailable: MediaHelp is no longer the selected subscription backend")
    if target and target.instance_key != mediahelp_instance_key(config.get_mediahelp_base()):
        raise SubscriptionStateUnavailable("state_unavailable: MediaHelp instance changed; retry against the current instance")


@contextmanager
def mediahelp_target(*, expected_instance_key: str | None = None, require_selected: bool = False):
    """Bind a reentrant operation target; reject a changed configuration at its boundary."""
    from .subscription_identity import SubscriptionStateUnavailable

    target = _target.get()
    if target is None:
        base = config.get_mediahelp_base()
        target = MediaHelpTarget(base_url=base, instance_key=mediahelp_instance_key(base), require_selected=require_selected)
    elif require_selected and not target.require_selected:
        target = MediaHelpTarget(target.base_url, target.instance_key, require_selected=True)
    if expected_instance_key is not None and target.instance_key != expected_instance_key:
        raise SubscriptionStateUnavailable("state_unavailable: MediaHelp instance does not match the expected target")
    token = _target.set(target)
    try:
        assert_mediahelp_target_current()
        yield target
        assert_mediahelp_target_current()
    finally:
        _target.reset(token)
