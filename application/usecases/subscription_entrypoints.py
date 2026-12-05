"""Select one subscription backend and normalize existing client preferences."""

from typing import TypeVar
from uuid import uuid4

from pydantic import TypeAdapter, ValidationError

from core.logging import get_span_id, get_trace_id
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, MediaActor
from ports.media_subscription_backend import NativeSubscriptionBackendPort, SubscriptionBackendPort
from ports.settings_provider import get_settings
from services.media_workflows.config import SearchKeywords

T = TypeVar("T")
LIBRARY_SCOPE = "library:default"
_SEARCH_SOURCES = {"tg_public", "tg_private", "pansou", "re0", "dian115", "crawler", "manual"}
_native_backend: NativeSubscriptionBackendPort | None = None
_legacy_backend: SubscriptionBackendPort | None = None
_KEYWORDS = TypeAdapter(SearchKeywords)


def select_subscription_backend(name: str, *, native: T | None, mediahelp: T | None) -> T:
    if name == "native":
        if native is None:
            raise MediaWorkflowError("MEDIA_RUNTIME_UNAVAILABLE", "原生订阅后端暂不可用")
        return native
    if name == "mediahelp":
        if mediahelp is None:
            raise MediaWorkflowError("MEDIAHELP_UNAVAILABLE", "MediaHelp 订阅后端暂不可用")
        return mediahelp
    raise MediaWorkflowError("VALIDATION_ERROR", "订阅后端配置值不合法")


def native_selected(settings=None) -> bool:
    value = settings if settings is not None else get_settings()
    return select_subscription_backend(getattr(value, "MEDIA_SUBSCRIPTION_BACKEND", "mediahelp"), native=True, mediahelp=False)


def set_native_subscription_backend(backend: NativeSubscriptionBackendPort) -> None:
    global _native_backend
    _native_backend = backend


def clear_native_subscription_backend(expected: NativeSubscriptionBackendPort) -> None:
    global _native_backend
    if _native_backend is expected:
        _native_backend = None


def get_native_subscription_backend() -> NativeSubscriptionBackendPort:
    return select_subscription_backend("native", native=_native_backend, mediahelp=None)


def set_legacy_subscription_backend(backend: SubscriptionBackendPort | None) -> None:
    """Bootstrap registers the MediaHelp compatibility backend; this layer never imports it."""
    global _legacy_backend
    _legacy_backend = backend


def get_subscription_backend() -> SubscriptionBackendPort:
    if native_selected():
        return get_native_subscription_backend()
    return select_subscription_backend("mediahelp", native=None, mediahelp=_legacy_backend)


def library_actor(origin: str, identity: str) -> MediaActor:
    return MediaActor(f"{origin}:{identity}", False, frozenset({LIBRARY_SCOPE}))


def entry_context(actor: MediaActor, origin: str, backend_instance_id: str) -> CommandContext:
    return CommandContext(
        actor_key=actor.key,
        origin=origin,
        request_id=uuid4().hex,
        trace_id=get_trace_id() or uuid4().hex,
        backend_instance_id=backend_instance_id,
        parent_span_id=get_span_id() or None,
    )


def normalize_legacy_search(
    keywords: str | list[str] | None,
    sources: str | list[str] | None,
    *,
    tg_public: bool,
    tg_private: bool,
) -> tuple[dict, list[dict]]:
    def values(raw, label: str) -> list[str]:
        raw = [] if raw is None else raw.split(",", 32) if isinstance(raw, str) else raw
        if not isinstance(raw, list) or len(raw) > 32 or any(not isinstance(value, str) or len(value) > 200 for value in raw):
            raise MediaWorkflowError("VALIDATION_ERROR", f"旧客户端{label}超过允许范围")
        return [value.strip() for value in raw]

    try:
        names = _KEYWORDS.validate_python(list(dict.fromkeys(value for value in values(keywords, "搜索词") if value)))
    except ValidationError:
        raise MediaWorkflowError("VALIDATION_ERROR", "搜索词最多 5 项，每项最多 100 字") from None
    providers, warnings = [], []
    seen = set()
    for position, value in enumerate(values(sources, "搜索来源"), 1):
        source = value.casefold()
        if not source or source in seen:
            continue
        seen.add(source)
        if source == "nullbr":
            warnings.append({"source": source, "code": "SOURCE_REMOVED"})
        elif source == "tg":
            for provider, configured in (("tg_public", tg_public), ("tg_private", tg_private)):
                if configured:
                    providers.append(provider)
                else:
                    warnings.append({"source": provider, "code": "SEARCH_CHANNEL_UNAVAILABLE"})
        elif source in _SEARCH_SOURCES or source == "hdhive":
            providers.append("re0" if source == "hdhive" else source)
        else:
            warnings.append({"source": f"#{position}", "code": "SEARCH_SOURCE_UNSUPPORTED"})
    return {"search_keywords": names, "search_sources": list(dict.fromkeys(providers))}, warnings


def uses_legacy_telegram(policy: dict) -> bool:
    sources = policy.get("search_sources")
    if isinstance(sources, str):
        sources = sources.split(",", 32)
    return isinstance(sources, list) and any(isinstance(source, str) and source.strip().casefold() == "tg" for source in sources)


def normalize_legacy_policy(policy: dict, *, tg_public: bool, tg_private: bool) -> tuple[dict, list[dict]]:
    fields, warnings = normalize_legacy_search(policy.get("search_keywords"), policy.get("search_sources"), tg_public=tg_public, tg_private=tg_private)
    return {**policy, **{name: value for name, value in fields.items() if policy.get(name) is not None}}, warnings


async def iter_subscriptions(actor: MediaActor, *, backend: SubscriptionBackendPort | None = None, **filters):
    selected = backend if backend is not None else get_subscription_backend()
    cursor = None
    while True:
        result = await selected.list(actor, cursor=cursor, limit=200, **filters)
        for item in result["items"]:
            if item.get("lifecycle") != "archived":
                yield item
        next_cursor = result["next_cursor"]
        if next_cursor is None:
            return
        if next_cursor == cursor:
            raise MediaWorkflowError("MEDIA_RUNTIME_UNAVAILABLE", "订阅列表分页未推进")
        cursor = next_cursor


def subscription_payload(
    tmdb_id: int,
    title: str,
    media_type: str,
    season: int | None,
    *,
    run_immediately: bool = True,
) -> dict:
    explicit = media_type == "tv" and season is not None
    return {
        "tmdb_id": tmdb_id,
        "title": title,
        "media_type": media_type,
        "selection": {"mode": "explicit" if explicit else "all", "seasons": [season] if explicit else [], "include_specials": explicit and season == 0},
        "run_immediately": run_immediately,
    }


def native_status() -> dict:
    try:
        backend = get_native_subscription_backend()
        identity = backend.backend_instance_id
        ready = bool(getattr(backend, "ready", True))
    except MediaWorkflowError as exc:
        return {"backend_instance_id": None, "ready": False, "reason": exc.code}
    return {"backend_instance_id": identity, "ready": ready, "reason": None if ready else "MEDIA_RUNTIME_UNAVAILABLE"}


def compatibility_view(row: dict) -> dict:
    selection = row["selection"]
    schedule = row.get("schedule") or {}
    return {
        "tmdb_id": row["tmdb_id"],
        "media_type": row["media_type"],
        "name": row.get("display_name") or row.get("title"),
        "uuid": row["subscription_id"],
        "cron": schedule.get("cron"),
        "selected_seasons": selection.get("seasons") or [],
        "year": row.get("year"),
        "full_season": selection.get("mode") == "all",
        "revision": row["revision"],
        "lifecycle": row["lifecycle"],
    }
