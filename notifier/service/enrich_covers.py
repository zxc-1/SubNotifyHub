from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logging import get_biz_logger
from notifier.errors import categorize_exc
from notifier.metadata.emby_meta import extract_local_meta
from notifier.models import EmbyItem, LocalMeta, NfoMeta, TmdbMeta
from notifier.service.common import cur_settings
from notifier.service.emby import (
    _build_emby_backdrop_url_for_item,
    _build_emby_primary_url_for_item,
    _refetch_item_from_emby,
)
from notifier.service.local_files import _find_series_fanart

biz = get_biz_logger(__name__)


def _resolve_poster_and_fanart(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    nfo: Optional[NfoMeta],
    is_adult: bool,
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """
    同时解析两套封面资源：

    - poster：竖图/主海报（UI 首选，TG 兜底）
    - fanart：横图/背景图（TG 首选）

    返回：
      (poster_path, poster_url, fanart_path, fanart_url)
    """
    poster_path: Optional[str] = None
    fanart_path: Optional[str] = None
    poster_url: Optional[str] = None
    fanart_url: Optional[str] = None

    def _find_local_poster_in_dir(d: Path) -> Optional[str]:
        try:
            bases = ["poster", "folder", "cover"]
            exts = [".jpg", ".jpeg", ".png", ".webp"]
            for b in bases:
                for e in exts:
                    p = d / f"{b}{e}"
                    if p.is_file():
                        return str(p)
                    p2 = d / f"{b.upper()}{e.upper()}"
                    if p2.is_file():
                        return str(p2)
        except OSError:
            return None
        return None

    def _find_poster_near_path(path: str, climb: int = 0) -> Optional[str]:
        try:
            p = Path(path)
            cur = p.parent
            hit = _find_local_poster_in_dir(cur)
            if hit:
                return hit
            for _ in range(climb):
                cur = cur.parent
                hit = _find_local_poster_in_dir(cur)
                if hit:
                    return hit
        except OSError:
            return None
        return None

    media_type = (local.media_type or "").lower()

    # ---------- 本地 poster ----------
    try:
        if local.path:
            climb = 3 if media_type in ("episode", "season", "series") else 0
            poster_path = _find_poster_near_path(local.path, climb=climb)
    except OSError as e:
        biz.detail("⚠️ 本地 poster 查找失败", 错误类型=categorize_exc(e), exc_info=True)
        poster_path = None

    # ---------- 本地 fanart ----------
    try:
        if local.path:
            if is_adult:
                # 成人：优先 NFO 指定 fanart_file，其次同目录 fanart.jpg
                if nfo and getattr(nfo, "fanart_file", None):
                    cand = Path(local.path).with_name(str(nfo.fanart_file))
                    if cand.is_file():
                        fanart_path = str(cand)
                if not fanart_path:
                    cand = Path(local.path).with_name("fanart.jpg")
                    if cand.is_file():
                        fanart_path = str(cand)
            else:
                if media_type in ("episode", "season", "series"):
                    fan = _find_series_fanart(local.path)
                    if fan:
                        fanart_path = fan
                else:
                    cand = Path(local.path).with_name("fanart.jpg")
                    if cand.is_file():
                        fanart_path = str(cand)
    except Exception:
        biz.detail("⚠️ 本地 fanart 查找失败", exc_info=True)
        fanart_path = None

    # ---------- 远程 URL ----------
    # poster_url：优先 Emby Primary，再 TMDB poster，再 NFO cover_url（成人），最后回退历史字段
    try:
        if is_adult and nfo and getattr(nfo, "cover_url", None):
            # 成人的“线上封面”更像 poster
            poster_url = str(nfo.cover_url)
    except Exception as e:
        biz.detail("⚠️ 解析 NFO cover_url 失败", 错误类型=categorize_exc(e), exc_info=True)

    if not poster_url:
        poster_url = getattr(local, "emby_primary_url", None) or getattr(local, "emby_image_url", None)

    if not poster_url and tmdb:
        poster_url = tmdb.poster_url

    # fanart_url：优先 Emby Backdrop，再 TMDB backdrop
    fanart_url = getattr(local, "emby_backdrop_url", None)
    if not fanart_url and tmdb:
        fanart_url = tmdb.backdrop_url

    return poster_path, poster_url, fanart_path, fanart_url


def _resolve_cover(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    nfo: Optional[NfoMeta],
    is_adult: bool,
) -> Tuple[Optional[str], Optional[str]]:
    """兼容旧接口：返回 (local_path, remote_url)。

    为了让旧逻辑尽量“像以前一样”：
    - local_path：优先 poster_path，其次 fanart_path
    - remote_url：优先 poster_url，其次 fanart_url
    """
    poster_path, poster_url, fanart_path, fanart_url = _resolve_poster_and_fanart(local, tmdb, nfo, is_adult)
    return (poster_path or fanart_path), (poster_url or fanart_url)


async def _ensure_covers_with_optional_refetch(
    item_id: Optional[str],
    item_raw: Dict[str, Any],
    item: EmbyItem,
    local_meta: LocalMeta,
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
    library_name: Optional[str],
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str], LocalMeta]:
    """确保封面资源。

    规则：
    - TG：优先 fanart（本地 fanart_path / 远程 fanart_url）。若没有 fanart，则按配置进行短时间回查 Emby。
      回查窗口结束仍无 fanart 时，由 TG 发送端再用 poster 兜底。
    - UI：不做等待；展示时按 poster -> fanart 的顺序选择（见 app.py 的 _ensure_web_cover）。
    """
    poster_path, poster_url, fanart_path, fanart_url = _resolve_poster_and_fanart(local_meta, tmdb_meta, nfo_meta, is_adult)
    biz.detail("ℹ️ 封面初始解析完成", 有poster=bool(poster_path or poster_url), 有fanart=bool(fanart_path or fanart_url))

    def _is_probably_invalid_emby_backdrop_url(url: Optional[str]) -> bool:
        """Detect a common false-positive in Emby backdrop URLs.

        Historically we could generate a tag-less ".../Images/Backdrop/0?..." URL.
        That URL frequently returns 404, but would still make fanart_url truthy,
        short-circuiting our refetch wait and TMDB fallback.
        """
        if not url:
            return False
        u = str(url)
        # Backdrop without tag is suspicious. Legit Emby backdrops should contain tag=...
        return ("/Images/Backdrop/" in u) and ("tag=" not in u)

    # 已有 fanart：无需回查（但要避免 tag-less backdrop URL 的假阳性）
    if fanart_path or (fanart_url and not _is_probably_invalid_emby_backdrop_url(fanart_url)):
        return poster_path, poster_url, fanart_path, fanart_url, local_meta

    # If fanart_url exists but looks invalid, drop it so downstream always treats it as missing.
    if fanart_url and _is_probably_invalid_emby_backdrop_url(fanart_url):
        biz.detail("ℹ️ 丢弃无效的 Emby backdrop URL 以允许回查/TMDB 兜底", url=fanart_url)
        fanart_url = None

    s = cur_settings()

    # 无 fanart，且不能回查：直接返回（poster 作为兜底在 content 里保留）
    if not s.EMBY_WAIT_FOR_IMAGE_ENABLED or not item_id:
        return poster_path, poster_url, fanart_path, fanart_url, local_meta

    # 若 Emby 未配置（base_url/api_key 缺失），回查会立刻返回 None。
    # 这种情况下不应进入等待循环，否则会“凭空延迟”直到超时。
    if not s.EMBY_BASE_URL or not s.EMBY_API_KEY:
        biz.detail("ℹ️ 跳过 Emby 回查等待（Emby 未配置）")
        return poster_path, poster_url, fanart_path, fanart_url, local_meta

    max_wait = max(0, int(s.EMBY_WAIT_FOR_IMAGE_MAX_WAIT))
    interval = max(1, int(s.EMBY_WAIT_FOR_IMAGE_INTERVAL))
    if max_wait == 0:
        return poster_path, poster_url, fanart_path, fanart_url, local_meta

    biz.detail(
        "ℹ️ fanart 缺失，准备在指定时间内尝试回查 Emby",
        最大等待秒=max_wait,
        item_id=item_id,
        标题=getattr(local_meta, "title", None),
    )

    deadline = time.monotonic() + max_wait
    attempt = 0

    best_poster_path = poster_path
    best_poster_url = poster_url
    best_fanart_path = fanart_path
    best_fanart_url = fanart_url
    best_local = local_meta

    while True:
        if time.monotonic() >= deadline:
            break

        attempt += 1
        biz.detail("ℹ️ 封面回查尝试", 尝试次数=attempt)

        # 先立即回查一次，避免每条新入库都被“强制等待 interval”
        fresh_raw, err = await _refetch_item_from_emby(item_id)
        if not fresh_raw:
            # If Emby is unreachable or request keeps failing, do NOT block the
            # notify pipeline by sleeping until max_wait. We only wait when
            # Emby is responsive but the image isn't ready yet.
            if err in ("not_configured", "network", "exception", "empty"):
                biz.detail("ℹ️ 封面回查提前中止", 错误=err)
                break
            # Unknown/soft failure: only retry if there's still time.
            if time.monotonic() + interval >= deadline:
                break
            await asyncio.sleep(interval)
            continue

        try:
            fresh_item = EmbyItem.model_validate(fresh_raw)
        except Exception:
            biz.fail(
                "❌ [Emby Item 回查解析]失败：无法解析从 Emby 服务器回查的媒体项目数据。"
                "可能原因：Emby API 返回数据格式变更、字段缺失、或数据类型不匹配。"
                "影响：该项目的封面更新将被跳过，使用原有封面信息",
                item_id=item_id,
                exc_info=True,
            )
            continue

        fresh_local = extract_local_meta(fresh_item, library_name)
        fresh_local.path = local_meta.path

        # 用最新 raw 生成 emby primary/backdrop URL
        try:
            fresh_local.emby_primary_url = _build_emby_primary_url_for_item(fresh_raw, fresh_item, fresh_local)
        except Exception:
            biz.detail("⚠️ 构建 Emby Primary URL 失败", exc_info=True)
            fresh_local.emby_primary_url = None
        try:
            fresh_local.emby_backdrop_url = _build_emby_backdrop_url_for_item(fresh_raw, fresh_item, fresh_local)
        except Exception:
            biz.detail("⚠️ 构建 Emby Backdrop URL 失败", exc_info=True)
            fresh_local.emby_backdrop_url = None

        # 兼容字段：保持为 primary
        if fresh_local.emby_primary_url:
            fresh_local.emby_image_url = fresh_local.emby_primary_url

        p_path, p_url, f_path, f_url = _resolve_poster_and_fanart(fresh_local, tmdb_meta, nfo_meta, is_adult)

        # 记住最新的 poster（用于兜底）
        if p_path or p_url:
            best_poster_path = p_path or best_poster_path
            best_poster_url = p_url or best_poster_url

        # fanart 一旦出现立即返回
        if f_path or f_url:
            biz.ok(
                "✅ 回查 Emby 成功获得 fanart",
                item_id=item_id,
                标题=getattr(fresh_local, "title", None),
            )
            return best_poster_path, best_poster_url, f_path, f_url, fresh_local

        best_local = fresh_local

    biz.warning(
        "⚠️ 在回查窗口内仍未取得 fanart，后续将使用 poster 兜底",
        最大等待秒=max_wait,
        item_id=item_id,
        标题=getattr(local_meta, "title", None),
    )
    return best_poster_path, best_poster_url, best_fanart_path, best_fanart_url, best_local
