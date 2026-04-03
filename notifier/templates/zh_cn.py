from __future__ import annotations

from typing import Optional

from domain.models import LocalMeta, MediaInfo, NfoMeta, TmdbMeta

from .zh_cn_av import render_av_notification
from .zh_cn_movie import render_movie_notification
from .zh_cn_series import render_series_notification


def render_notification(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    mediainfo: Optional[MediaInfo],
    is_adult: bool,
    nfo: Optional[NfoMeta] = None,
) -> str:
    """中文通知模板入口：

    - 成人：AV 模板
    - 普通：按 media_type 分流为剧集 / 电影 模板
    只负责文字，封面在 services 里处理。
    """
    if is_adult:
        return render_av_notification(local, tmdb, mediainfo, nfo)

    media_type = (getattr(local, "media_type", "") or "").lower()
    is_series = media_type in ("episode", "season", "series")

    if is_series:
        return render_series_notification(local, tmdb, mediainfo, nfo)

    return render_movie_notification(local, tmdb, mediainfo, nfo)
