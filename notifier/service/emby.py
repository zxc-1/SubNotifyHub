from __future__ import annotations

import time
from dataclasses import dataclass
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


@dataclass
class EmbyRequestStats:
    """用于统计一次封面解析链路中的 Emby 请求情况（避免逐条 GET 日志刷屏）。"""

    slow_threshold_ms: int = 800
    request_count: int = 0
    success_count: int = 0
    fail_count: int = 0
    slow_count: int = 0
    total_ms: int = 0

    def record(self, *, dt_ms: int | None, status_code: int | None, ok: bool) -> None:
        self.request_count += 1
        if dt_ms is not None:
            self.total_ms += int(dt_ms)
            if int(dt_ms) > int(self.slow_threshold_ms):
                self.slow_count += 1
        if ok:
            self.success_count += 1
        else:
            self.fail_count += 1


def _has_cover(fanart_path: Optional[str], cover_url: Optional[str]) -> bool:
    """当前这条 meta 是否已经有可用封面。"""
    return bool(fanart_path or cover_url)


def _resolve_ctx_http_client() -> AsyncHttpClient | None:
    ctx = get_ctx_optional()
    if ctx is None:
        return None
    try:
        return getattr(ctx, "http_client", None)
    except Exception as e:
        biz.warn_once("⚠️ 获取 ctx.http_client 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return None


def _record_emby_request_metric(dt_ms: int | None) -> None:
    if dt_ms is None:
        return
    try:
        metrics.observe("external_request_ms", float(dt_ms), labels={"service": "emby"})
    except Exception as e:
        biz.warn_once("⚠️ 记录 Emby 请求耗时指标失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)


def _record_emby_result_metric(success: bool) -> None:
    metric_name = "external_success_total" if success else "external_error_total"
    try:
        metrics.inc(metric_name, labels={"service": "emby"})
    except Exception as e:
        biz.warn_once(
            f"⚠️ 记录 Emby {'成功' if success else '错误'}指标失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            exc=e,
        )


def _log_emby_refetch_status(*, status_code: int, dt_ms: int, url: str) -> None:
    if int(status_code) >= 400:
        biz.warn(
            "⚠️ Emby 回查响应异常：HTTP 状态码不为 2xx，可能导致封面回查失败。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查 Emby 服务/反代是否正常、API Key 是否有效、以及是否触发限流。",
            阶段="Emby回查",
            状态码=int(status_code),
            耗时ms=dt_ms,
            路径=url,
        )
        return
    if dt_ms > 800:
        biz.warn(
            "⚠️ Emby 回查较慢：请求耗时较长，可能导致封面回查整体变慢。建议检查 Emby 负载/网络/反代延迟，必要时调大回查超时。",
            阶段="Emby回查",
            状态码=int(status_code),
            耗时ms=dt_ms,
            路径=url,
            建议="检查 Emby 负载/网络/反代延迟，必要时调大回查超时",
        )


def _handle_emby_refetch_response(
    *,
    resp: Any,
    dt_ms: int,
    url: str,
    stats: EmbyRequestStats | None,
) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    status_code = int(resp.status_code)
    _log_emby_refetch_status(status_code=status_code, dt_ms=dt_ms, url=url)
    if stats is not None:
        stats.record(dt_ms=dt_ms, status_code=status_code, ok=status_code < 400)
    _record_emby_request_metric(dt_ms)

    if status_code >= 400:
        _record_emby_result_metric(False)
        return None, f"status_{status_code}"

    data = resp.json() or {}
    if not isinstance(data, dict):
        _record_emby_result_metric(False)
        return None, "invalid_shape"
    items = data.get("Items") or []
    if not isinstance(items, list):
        _record_emby_result_metric(False)
        return None, "invalid_shape"
    _record_emby_result_metric(True)
    if not items:
        return None, "empty"
    return items[0], None


async def _refetch_item_from_emby(item_id: str, *, stats: EmbyRequestStats | None = None) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    """向 Emby 再查一次该 Item，主要是为了拿到更新后的 ImageTags / ProviderIds 等信息。"""
    s = cur_settings()
    if not s.EMBY_BASE_URL or not s.EMBY_API_KEY:
        return None, "not_configured"

    # Prefer port-level http client from ctx to avoid notifier->httpx dependency.
    http = _resolve_ctx_http_client()
    if http is None:
        biz.warn(
            "⚠️ Emby 回查已跳过：ctx.http_client 不可用，无法发起回查请求。建议检查 app_context 是否注入 http_client，或确认通知服务已启用 HTTP 端口实现。",
            阶段="Emby回查",
            stage="emby_lookup",
            reason="missing_http_client",
        )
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
        return _handle_emby_refetch_response(resp=resp, dt_ms=dt, url=url, stats=stats)

    except (HttpTimeoutError, HttpRequestError):
        if stats is not None:
            stats.record(dt_ms=None, status_code=None, ok=False)
        biz.warn(
            "⚠️ 回查 Emby Item 网络失败：将影响封面回查结果。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            阶段="Emby回查",
            条目ID=item_id,
            建议="检查 Emby 是否可达、网络/反代是否稳定",
            exc_info=True,
        )
        _record_emby_result_metric(False)
        return None, "network"
    except Exception as e:
        if stats is not None:
            stats.record(dt_ms=None, status_code=None, ok=False)
        cat = categorize_exc(e)
        biz.fail(
            "❌ 回查 Emby Item 失败：将影响封面回查结果。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
            阶段="Emby回查",
            错误类型=cat,
            条目ID=item_id,
            建议="检查 Emby 接口/反代/网络，或查看上方异常堆栈定位原因",
            exc_info=True,
        )
        _record_emby_result_metric(False)
        return None, "exception"


def _pick_best_backdrop_from_images_payload(payload: Any) -> tuple[int, str] | None:
    """从 Emby Images 列表接口 payload 中挑选一个可用 Backdrop（index, tag）。

    该接口返回结构在不同版本/反代下可能略有差异：
    - list[dict]
    - {"Images": list[dict]}

    注意：tag 缺失的 Backdrop URL 极易 404，因此只选择包含 Tag 的项。
    """

    images: Any = payload
    if isinstance(payload, dict):
        images = payload.get("Images") or payload.get("items") or payload.get("Items") or payload.get("images")
    if not isinstance(images, list):
        return None

    candidates: list[tuple[int, str]] = []
    for it in images:
        if not isinstance(it, dict):
            continue
        t = (it.get("ImageType") or it.get("Type") or "").lower()
        if t != "backdrop":
            continue
        tag = it.get("Tag") or it.get("tag")
        if not tag:
            continue
        idx = it.get("ImageIndex")
        try:
            idx_i = int(idx) if idx is not None else 0
        except Exception:
            idx_i = 0
        candidates.append((idx_i, str(tag)))

    if not candidates:
        return None
    # Prefer index 0 (usually the primary backdrop)
    candidates.sort(key=lambda x: x[0])
    return candidates[0]


async def _probe_emby_backdrop_url_from_images(
    item_id: str,
    *,
    stats: EmbyRequestStats | None = None,
) -> tuple[Optional[str], Optional[str]]:
    """快速探测 Emby Backdrop（通过 Images 列表接口发现 tag+index）。

    返回：(backdrop_url, err_reason)
    仅用于 fanart 缺失时的“快探测”步骤，避免直接进入等待窗口。
    """
    s = cur_settings()
    if not s.EMBY_BASE_URL or not s.EMBY_API_KEY:
        return None, "not_configured"

    http: AsyncHttpClient | None = None
    ctx = get_ctx_optional()
    if ctx is not None:
        try:
            http = getattr(ctx, "http_client", None)
        except Exception as e:
            biz.warn_once("⚠️ 获取 ctx.http_client 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            http = None
    if http is None:
        return None, "no_http"

    base = str(s.EMBY_BASE_URL or "").rstrip("/")
    url = f"{base}/Items/{item_id}/Images"
    params = {"api_key": s.EMBY_API_KEY}

    try:
        t0 = time.monotonic()
        resp = await http.get(url, params=params, timeout=get_timeout(TimeoutCategory.HTTP_SHORT))
        dt = int((time.monotonic() - t0) * 1000)
        if stats is not None:
            stats.record(dt_ms=dt, status_code=int(resp.status_code), ok=int(resp.status_code) < 400)

        if int(resp.status_code) >= 400:
            return None, f"status_{int(resp.status_code)}"

        payload = resp.json()
        picked = _pick_best_backdrop_from_images_payload(payload)
        if not picked:
            return None, "no_backdrop"
        idx, tag = picked

        backdrop_url = f"{base}/Items/{item_id}/Images/Backdrop/{idx}?tag={tag}&api_key={s.EMBY_API_KEY}"
        return backdrop_url, None

    except (HttpTimeoutError, HttpRequestError):
        if stats is not None:
            stats.record(dt_ms=None, status_code=None, ok=False)
        return None, "network"
    except Exception as e:
        if stats is not None:
            stats.record(dt_ms=None, status_code=None, ok=False)
        cat = categorize_exc(e)
        biz.fail(
            "❌ 探测 Emby Backdrop 失败：调用 Images 列表接口时发生异常。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
            阶段="Emby回查",
            错误类型=cat,
            条目ID=item_id,
            exc_info=True,
        )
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

    candidates = _build_emby_image_candidates(item_raw, item, local)
    if not candidates:
        return None
    item_id, kind, tag, index = candidates[0]
    return _format_emby_image_url(base, api_key, item_id=item_id, kind=kind, tag=tag, index=index)


def _format_emby_image_url(
    base: str,
    api_key: str,
    *,
    item_id: str,
    kind: str,
    tag: Optional[str] = None,
    index: Optional[int] = None,
) -> str:
    if kind.lower() == "backdrop":
        idx = 0 if index is None else index
        if tag:
            return f"{base}/Items/{item_id}/Images/Backdrop/{idx}?tag={tag}&api_key={api_key}"
        return f"{base}/Items/{item_id}/Images/Backdrop/{idx}?api_key={api_key}"
    if tag:
        return f"{base}/Items/{item_id}/Images/Primary?tag={tag}&api_key={api_key}"
    return f"{base}/Items/{item_id}/Images/Primary?api_key={api_key}"


def _build_emby_image_candidates(
    item_raw: Dict[str, Any],
    item: EmbyItem,
    local: LocalMeta,
) -> list[tuple[str, str, Optional[str], Optional[int]]]:
    media_type = (local.media_type or "").lower()
    image_tags = item_raw.get("ImageTags") or {}
    backdrop_tags = item_raw.get("BackdropImageTags") or []
    series_id = item_raw.get("SeriesId")
    series_primary_tag = item_raw.get("SeriesPrimaryImageTag")
    series_backdrop_tags = item_raw.get("SeriesBackdropImageTags") or []

    candidates: list[tuple[str, str, Optional[str], Optional[int]]] = []
    if media_type in ("episode", "season", "series") and series_id:
        candidates.append((str(series_id), "Primary", series_primary_tag, None))
        if series_backdrop_tags:
            candidates.append((str(series_id), "Backdrop", series_backdrop_tags[0], 0))
        candidates.append((str(series_id), "Primary", None, None))

    if "Primary" in image_tags:
        candidates.append((str(item.Id), "Primary", image_tags["Primary"], None))
    if backdrop_tags:
        candidates.append((str(item.Id), "Backdrop", backdrop_tags[0], 0))
    candidates.append((str(item.Id), "Primary", None, None))
    return candidates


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
