from __future__ import annotations

from typing import List, Optional

from core.logging import get_biz_logger
from notifier.models import LocalMeta, NfoMeta, TmdbMeta

biz = get_biz_logger(__name__)


def _fill_actors_from_tmdb(local: LocalMeta, tmdb: Optional[TmdbMeta]) -> None:
    """
    如果本地（Emby）没有演员信息，尝试从 TMDB credits.cast 填充最多 3 个演员。
    只读，不返回，直接修改 local.actors。
    """
    # 已经有演员了就不覆盖（让 Emby 数据优先）
    if local.actors:
        return
    if not tmdb or not getattr(tmdb, "raw", None):
        return

    raw = tmdb.raw or {}
    credits = raw.get("credits") or {}
    cast = credits.get("cast") or []
    if not isinstance(cast, list):
        return

    names: List[str] = []
    for c in cast:
        if not isinstance(c, dict):
            continue
        name = (c.get("name") or c.get("original_name") or "").strip()
        if not name:
            continue
        if name in names:
            continue
        names.append(name)
        if len(names) >= 3:
            break

    if names:
        local.actors = names


def _merge_nfo_into_local(local: LocalMeta, nfo: NfoMeta) -> LocalMeta:
    data = local.model_dump()
    # 优先使用 NFO 的 title/original_title/year/mpaa/website/genres/actresses/code
    if nfo.title:
        data["title"] = nfo.title
    if nfo.original_title:
        data["original_title"] = nfo.original_title
    if nfo.year:
        data["year"] = nfo.year
    if nfo.mpaa:
        data["mpaa"] = nfo.mpaa
    if nfo.website:
        data["website"] = nfo.website
    if nfo.genres:
        data["genres"] = nfo.genres
    if nfo.actresses:
        data["actresses"] = nfo.actresses
    if nfo.code:
        data["code"] = nfo.code
    if nfo.tmdb_id:
        data["tmdb_id"] = nfo.tmdb_id
    if nfo.imdb_id:
        data["imdb_id"] = nfo.imdb_id
    if nfo.plot and not data.get("overview"):
        data["overview"] = nfo.plot
    return LocalMeta(**data)
