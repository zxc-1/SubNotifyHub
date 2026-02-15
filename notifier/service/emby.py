from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any, Dict, Optional

if TYPE_CHECKING:
    from domain.models import EmbyItem, LocalMeta

from core.logging import get_biz_logger
from core.metrics import metrics
from notifier.errors import categorize_exc
from ports.app_context import get_ctx_optional
from ports.http_client import AsyncHttpClient, HttpRequestError, HttpTimeoutError
from settings.timeouts import TimeoutCategory, get_timeout

from .common import cur_settings

biz = get_biz_logger(__name__)


def _has_cover(fanart_path: Optional[str], cover_url: Optional[str]) -> bool:
    """当前这条 meta 是否已经有可用封面。"""
    return bool(fanart_path or cover_url)


async def _refetch_item_from_emby(item_id: str) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    """向 Emby 再查一次该 Item，主要是为了拿到更新后的 ImageTags / ProviderIds 等信息。"""
    s = cur_settings()
    if not s.EMBY_BASE_URL or not s.EMBY_API_KEY:
        return None, "not_configured"

    # Prefer port-level http client from ctx to avoid notifier->httpx dependency.
    http: AsyncHttpClient | None = None
    ctx = get_ctx_optional()
    if ctx is not None:
        try:
            http = getattr(ctx, "http_client", None)
        except Exception:
            biz.detail("⚠️ 获取 ctx.http_client 失败", exc_info=True)
            http = None
    if http is None:
        biz.warning("⚠️ ctx.http_client 不可用，跳过 Emby 回查", stage="emby_lookup", reason="missing_http_client")
        return None, "no_http"

    base = str(s.EMBY_BASE_URL or "").rstrip("/")
    url = f"{base}/Items"
    params = {
        "Ids": item_id,
        "Fields": "ImageTags,BackdropImageTags,SeriesId,SeriesPrimaryImageTag,SeriesBackdropImageTags,ProviderIds",
        "api_key": s.EMBY_API_KEY,
    }

    try:
        biz.detail("Emby GET 请求开始", stage="emby_get", 路径=url)
        t0 = time.monotonic()
        resp = await http.get(url, params=params, timeout=get_timeout(TimeoutCategory.TMDB_API))
        dt = int((time.monotonic() - t0) * 1000)
        biz.ok("Emby GET 请求完成", stage="emby_get", 状态码=resp.status_code, 耗时ms=dt)
        try:
            metrics.observe("external_request_ms", float(dt), labels={"service": "emby"})
        except Exception:
            biz.detail("⚠️ 记录 Emby 请求耗时指标失败", exc_info=True)
            pass

        if int(resp.status_code) >= 400:
            # Treat non-2xx as failure. 429/5xx will be categorized as network by upstream.
            try:
                metrics.inc("external_error_total", labels={"service": "emby"})
            except Exception:
                biz.detail("⚠️ 记录 Emby 错误指标失败", exc_info=True)
                pass
            return None, f"status_{int(resp.status_code)}"

        data = resp.json() or {}
        items = data.get("Items") or []
        if not items:
            try:
                metrics.inc("external_success_total", labels={"service": "emby"})
            except Exception:
                biz.detail("⚠️ 记录 Emby 成功指标失败", exc_info=True)
                pass
            return None, "empty"
        try:
            metrics.inc("external_success_total", labels={"service": "emby"})
        except Exception:
            biz.detail("⚠️ 记录 Emby 成功指标失败", exc_info=True)
            pass
        return items[0], None

    except (HttpTimeoutError, HttpRequestError):
        biz.detail("⚠️ 回查 Emby Item 网络失败", item_id=item_id, exc_info=True)
        try:
            metrics.inc("external_error_total", labels={"service": "emby"})
        except Exception:
            biz.detail("⚠️ 记录 Emby 错误指标失败", exc_info=True)
            pass
        return None, "network"
    except Exception as e:
        cat = categorize_exc(e)
        biz.fail("❌ 回查 Emby Item 失败", 错误类型=cat, item_id=item_id, exc_info=True)
        try:
            metrics.inc("external_error_total", labels={"service": "emby"})
        except Exception:
            biz.detail("⚠️ 记录 Emby 错误指标失败", exc_info=True)
            pass
        return None, "exception"


def _build_emby_image_url_for_item(
    item_raw: Dict[str, Any],
    item: EmbyItem,
    local: LocalMeta,
) -> Optional[str]:
    """
    根据 Emby Webhook 的 Item 信息拼出一条默认封面 URL。

    优先级（非成人）：
    - 剧集：优先整部剧的 Primary 图，其次 Series Backdrop，再次当前条目的 Primary/Backdrop
    - 电影：当前条目的 Primary 图，其次 Backdrop
    """
    s = cur_settings()
    base = str(s.EMBY_BASE_URL or "").rstrip("/")
    api_key = s.EMBY_API_KEY
    if not base or not api_key:
        return None

    media_type = (local.media_type or "").lower()

    image_tags = item_raw.get("ImageTags") or {}
    backdrop_tags = item_raw.get("BackdropImageTags") or []

    series_id = item_raw.get("SeriesId")
    series_primary_tag = item_raw.get("SeriesPrimaryImageTag")
    series_backdrop_tags = item_raw.get("SeriesBackdropImageTags") or []

    def _url(item_id: str, kind: str, tag: Optional[str] = None, index: Optional[int] = None) -> str:
        # kind: "Primary" 或 "Backdrop"。tag 可能缺失（新入库时 webhook payload 未带 ImageTags），
        # Emby 依然允许不带 tag 访问图片（用 api_key 鉴权即可）。
        if kind.lower() == "backdrop":
            # Backdrop 需要带 index
            idx = 0 if index is None else index
            if tag:
                return f"{base}/Items/{item_id}/Images/Backdrop/{idx}?tag={tag}&api_key={api_key}"
            return f"{base}/Items/{item_id}/Images/Backdrop/{idx}?api_key={api_key}"
        # Primary
        if tag:
            return f"{base}/Items/{item_id}/Images/Primary?tag={tag}&api_key={api_key}"
        return f"{base}/Items/{item_id}/Images/Primary?api_key={api_key}"

    # ----- 剧集：Episode / Season / Series -----
    if media_type in ("episode", "season", "series"):
        # 1) 整部剧的 Primary（最稳定的封面）
        if series_id:
            if series_primary_tag:
                return _url(series_id, "Primary", series_primary_tag)
            # 若有整部剧 Backdrop，优先用它兜底
            if series_backdrop_tags:
                return _url(series_id, "Backdrop", series_backdrop_tags[0], 0)
            # tag 缺失时也尝试 Primary（部分 webhook payload 未带 SeriesPrimaryImageTag）
            return _url(series_id, "Primary", None)

        # 2) 当前条目的 Primary
        if "Primary" in image_tags:
            return _url(item.Id, "Primary", image_tags["Primary"])

        # 3) 当前条目的 Backdrop（兜底）
        if backdrop_tags:
            return _url(item.Id, "Backdrop", backdrop_tags[0], 0)

        # 4) 再尝试 Primary（不带 tag）
        return _url(item.Id, "Primary", None)

    # ----- 电影 / 其它类型 -----
    # 1) 自身 Primary（优先 poster）
    if "Primary" in image_tags:
        return _url(item.Id, "Primary", image_tags["Primary"])

    # 2) 自身 Backdrop
    if backdrop_tags:
        return _url(item.Id, "Backdrop", backdrop_tags[0], 0)

    # 3) 再尝试 Primary（不带 tag）
    return _url(item.Id, "Primary", None)


def _build_emby_primary_url_for_item(
    item_raw: Dict[str, Any],
    item: EmbyItem,
    local: LocalMeta,
) -> Optional[str]:
    """构造 Emby Primary(Poster) URL（只返回 Primary，不返回 Backdrop）。"""
    s = cur_settings()
    base = str(s.EMBY_BASE_URL or "").rstrip("/")
    api_key = s.EMBY_API_KEY
    if not base or not api_key:
        return None

    media_type = (local.media_type or "").lower()
    image_tags = item_raw.get("ImageTags") or {}
    series_id = item_raw.get("SeriesId")
    series_primary_tag = item_raw.get("SeriesPrimaryImageTag")

    def _primary(item_id: str, tag: Optional[str] = None) -> str:
        if tag:
            return f"{base}/Items/{item_id}/Images/Primary?tag={tag}&api_key={api_key}"
        return f"{base}/Items/{item_id}/Images/Primary?api_key={api_key}"

    # 剧集：优先整部剧 Primary，其次当前条目 Primary
    if media_type in ("episode", "season", "series"):
        if series_id:
            if series_primary_tag:
                return _primary(series_id, series_primary_tag)
            return _primary(series_id, None)
        if "Primary" in image_tags:
            return _primary(item.Id, image_tags.get("Primary"))
        return _primary(item.Id, None)

    # 电影/其它：自身 Primary
    if "Primary" in image_tags:
        return _primary(item.Id, image_tags.get("Primary"))
    return _primary(item.Id, None)


def _build_emby_backdrop_url_for_item(
    item_raw: Dict[str, Any],
    item: EmbyItem,
    local: LocalMeta,
) -> Optional[str]:
    """构造 Emby Backdrop(Fanart) URL（优先 Backdrop，不返回 Primary）。"""
    s = cur_settings()
    base = str(s.EMBY_BASE_URL or "").rstrip("/")
    api_key = s.EMBY_API_KEY
    if not base or not api_key:
        return None

    media_type = (local.media_type or "").lower()

    backdrop_tags = item_raw.get("BackdropImageTags") or []
    series_id = item_raw.get("SeriesId")
    series_backdrop_tags = item_raw.get("SeriesBackdropImageTags") or []

    def _backdrop(item_id: str, tag: Optional[str] = None, index: int = 0) -> str:
        if tag:
            return f"{base}/Items/{item_id}/Images/Backdrop/{index}?tag={tag}&api_key={api_key}"
        return f"{base}/Items/{item_id}/Images/Backdrop/{index}?api_key={api_key}"

    # 剧集：优先整部剧 Backdrop，其次当前条目 Backdrop
    if media_type in ("episode", "season", "series"):
        if series_id:
            # IMPORTANT: Only treat Backdrop as available when Emby provides tags.
            # A tag-less ".../Backdrop/0" URL is frequently a 404 and will create a
            # false-positive fanart_url, short-circuiting our refetch + TMDB fallback.
            if series_backdrop_tags:
                return _backdrop(series_id, series_backdrop_tags[0], 0)
            return None
        if backdrop_tags:
            return _backdrop(item.Id, backdrop_tags[0], 0)
        return None

    # 电影/其它：自身 Backdrop
    if backdrop_tags:
        return _backdrop(item.Id, backdrop_tags[0], 0)
    # Do NOT generate a tag-less backdrop URL (very often 404).
    return None


def _extract_path_from_item_raw(item_raw: Dict[str, Any]) -> Optional[str]:
    path = item_raw.get("Path")
    if path:
        return path
    media_sources = item_raw.get("MediaSources") or []
    if media_sources and isinstance(media_sources, list):
        first = media_sources[0]
        if isinstance(first, dict) and first.get("Path"):
            return first["Path"]
    return None
