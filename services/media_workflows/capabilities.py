"""Report each native media feature with its actions, or the reason it is unavailable."""

from collections.abc import Iterable

from ports.notification_delivery import DeliveryChannel

# Channels whose deliveries return a receipt that confirms or rejects every part.
RECEIPT_CHANNELS = frozenset({"telegram"})


def notification_feature(channels: Iterable[DeliveryChannel], reason: str | None) -> dict:
    """Only a configured receipt channel makes notifications available; dry run and dummy never do."""
    channels = tuple(channels)
    tracked = sorted({c.channel for c in channels if c.channel in RECEIPT_CHANNELS and not c.skipped and c.destination and c.credential_revision})
    unsupported = sorted({c.channel for c in channels if c.channel not in RECEIPT_CHANNELS and c.channel != "dummy"})
    if reason is None and not tracked:
        if any(c.channel in RECEIPT_CHANNELS for c in channels):
            reason = "CREDENTIAL_UNAVAILABLE"
        else:
            reason = "NOTIFICATION_RECEIPT_UNSUPPORTED" if unsupported else "NOTIFICATION_DRY_RUN"
    return {
        "available": reason is None,
        "reason": reason,
        "actions": [] if reason else ["test"],
        "tracked_channels": tracked,
        "unsupported_channels": unsupported,
        "supports_images": False,
    }


def build_capabilities(
    enabled: bool,
    schema_ready: bool,
    handlers: frozenset[str],
    dependency_status: dict[str, str | None],
    channels: Iterable[DeliveryChannel] = (),
) -> dict:
    reason = "MEDIA_WORKFLOWS_DISABLED" if not enabled else dependency_status.get("runtime")
    if reason is None and not schema_ready:
        reason = "MEDIA_SCHEMA_REQUIRED"

    def feature(kind: str, action: str, extra_reason: str | None = None):
        dependency = reason or dependency_status.get(kind) or (None if kind in handlers else "ACTION_NOT_SUPPORTED") or extra_reason
        return {"available": dependency is None, "reason": dependency, "actions": [] if dependency else [action]}

    raw = feature("strm.generate", "generate")
    organized_reason = dependency_status.get("strm.organized") if "library.analyze" in handlers else "ACTION_NOT_SUPPORTED"
    return {
        "tasks": feature("jobs", "manage"),
        "directory_scan": feature("library.scan", "scan"),
        "strm": raw,
        "strm_modes": {"raw": raw, "organized": feature("strm.generate", "generate", organized_reason)},
        "organization": feature("plan.execute", "execute"),
        "playback": feature("playback", "play"),
        "subscriptions": feature("subscription.run", "run"),
        "telegram_commands": feature("telegram.command", "run"),
        "acquisition": {
            name: feature(kind, "save")
            for name, kind in (
                ("pan115_receive", "pan115_receive"),
                ("pan115_offline", "acquisition.offline"),
                ("native_receive", "native_receive"),
                ("rapid", "rapid"),
            )
        },
        "automations": feature("automation.run", "manage"),
        "maintenance": feature("maintenance.run", "manage"),
        "life_events": feature("life_monitor", "monitor"),
        "strm_conversion": feature("strm.convert", "convert"),
        "share_playback": feature("share.strm", "generate"),
        "notifications": notification_feature(channels, reason),
    }


def binding_dependencies(bindings: list[dict], *, allowed_roots: bool, confirmed_video: bool | None) -> dict[str, str]:
    """Reasons that follow from the verified accounts and STRM output roots."""
    verified = {binding["provider_id"] for binding in bindings if binding["state"] == "verified"}
    dependencies: dict[str, str] = {}
    if not verified & {"quark", "uc", "cloud189"}:
        dependencies["native_receive"] = "CREDENTIAL_UNAVAILABLE"
    if "pan115" not in verified:
        for kind in ("pan115_receive", "acquisition.offline", "rapid", "life_monitor"):
            dependencies[kind] = "CREDENTIAL_UNAVAILABLE"
    if not verified:
        for kind in ("library.scan", "strm.generate", "playback", "share.strm"):
            dependencies[kind] = "CREDENTIAL_UNAVAILABLE"
    if not allowed_roots:
        for kind in ("strm.generate", "share.strm", "life_monitor", "strm.convert"):
            dependencies.setdefault(kind, "PATH_OUTSIDE_ALLOWED_ROOT")
    elif verified and confirmed_video is False:
        dependencies["strm.organized"] = "ANALYSIS_REVIEW_REQUIRED"
    return dependencies
