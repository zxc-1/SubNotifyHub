"""Template rendering facade.

P2 goal: make template rendering **registry-based** and **config-driven**.

Backwards compatibility:
  - Existing call sites use: ``from notifier.templates import renderer``
  - ``renderer.render(...)`` remains supported

New behavior:
  - Built-in template renderer is registered under key: ``zh_cn``
  - Active renderer is selected by ``Settings.TEMPLATE_RENDERER``
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from domain.models import LocalMeta, MediaInfo, NfoMeta, TmdbMeta


def _exceptions_module():
    return import_module("core.exceptions.base")


def _settings_module():
    return import_module("settings.runtime")


def _registry_module():
    return import_module(".registry", __name__)


def _zh_cn_module():
    return import_module(".zh_cn", __name__)


def _render_zh_cn(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    mediainfo: Optional[MediaInfo],
    is_adult: bool,
    nfo: Optional[NfoMeta] = None,
) -> str:
    return _zh_cn_module().render_notification(local, tmdb, mediainfo, is_adult, nfo)


def _ensure_builtin_renderer_registered():
    registry = _registry_module().default_registry
    if registry.get("zh_cn") is not _render_zh_cn:
        _registry_module().register("zh_cn")(_render_zh_cn)
        registry = _registry_module().default_registry
    return registry


class TemplateRendererProxy:
    """A proxy that selects the actual renderer on each call.

    This keeps hot-reload viable (reload_settings) and allows config toggles
    without restarting the process.
    """

    def render(
        self,
        local: LocalMeta,
        tmdb: Optional[TmdbMeta],
        mediainfo: Optional[MediaInfo],
        is_adult: bool,
        nfo: Optional[NfoMeta] = None,
    ) -> str:
        s = _settings_module().get_settings()
        name = str(getattr(s, "TEMPLATE_RENDERER", "zh_cn") or "zh_cn").strip().lower()
        registry = _ensure_builtin_renderer_registered()
        fn = registry.get(name) or registry.get("zh_cn")
        if fn is None:
            # Should never happen, but keep a clear error if registry is corrupted.
            raise _exceptions_module().ConfigurationError("no template renderer registered")
        return fn(local, tmdb, mediainfo, is_adult, nfo)


# Global renderer proxy (public API)
renderer = TemplateRendererProxy()
_ensure_builtin_renderer_registered()

__all__ = ["renderer", "TemplateRendererProxy", "default_registry", "register"]


def __getattr__(name: str):
    if name == "default_registry":
        return _registry_module().default_registry
    if name == "register":
        return _registry_module().register
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
