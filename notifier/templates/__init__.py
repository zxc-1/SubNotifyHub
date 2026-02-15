from __future__ import annotations

from typing import Optional

from core.exceptions.base import ConfigurationError
from settings.runtime import get_settings

from ..models import LocalMeta, MediaInfo, NfoMeta, TmdbMeta
from . import zh_cn
from .registry import default_registry, register

"""Template rendering facade.

P2 goal: make template rendering **registry-based** and **config-driven**.

Backwards compatibility:
  - Existing call sites use: ``from notifier.templates import renderer``
  - ``renderer.render(...)`` remains supported

New behavior:
  - Built-in template renderer is registered under key: ``zh_cn``
  - Active renderer is selected by ``Settings.TEMPLATE_RENDERER``
"""


# Register built-in renderer function (plugins may register more).
@register("zh_cn")
def _render_zh_cn(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    mediainfo: Optional[MediaInfo],
    is_adult: bool,
    nfo: Optional[NfoMeta] = None,
) -> str:
    return zh_cn.render_notification(local, tmdb, mediainfo, is_adult, nfo)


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
        s = get_settings()
        name = str(getattr(s, "TEMPLATE_RENDERER", "zh_cn") or "zh_cn").strip().lower()
        fn = default_registry.get(name) or default_registry.get("zh_cn")
        if fn is None:
            # Should never happen, but keep a clear error if registry is corrupted.
            raise ConfigurationError("no template renderer registered")
        return fn(local, tmdb, mediainfo, is_adult, nfo)


# Global renderer proxy (public API)
renderer = TemplateRendererProxy()
