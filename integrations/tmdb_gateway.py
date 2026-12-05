from __future__ import annotations

import asyncio
import time
from typing import Any, Mapping

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger
from ports.http_client import AsyncHttpClient, HttpDecodeError, HttpRequestError, HttpTimeoutError
from ports.tmdb import TmdbGateway

biz = get_biz_logger(__name__)


def _load_optional_metrics(path: str):
    try:
        from core.metrics import metrics  # type: ignore

        return metrics
    except (ImportError, AttributeError):
        biz.detail("metrics 模块导入失败，将跳过 metrics 记录", 路径=path)
        return None


def _observe_tmdb_request(metrics_obj: Any, dt_ms: int, path: str) -> None:
    try:
        if metrics_obj:
            metrics_obj.observe("external_request_ms", float(dt_ms), labels={"service": "tmdb"})
    except (ValueError, TypeError, AttributeError, RuntimeError):
        biz.detail("metrics 记录失败", 耗时=dt_ms, 路径=path)


def _inc_tmdb_metric(metrics_obj: Any, metric_name: str, path: str, **fields: Any) -> None:
    try:
        if metrics_obj:
            metrics_obj.inc(metric_name, labels={"service": "tmdb"})
    except (ValueError, TypeError, AttributeError, RuntimeError):
        biz.detail("metrics 计数失败", 路径=path, **fields)


def _tmdb_json_from_response(resp: Any, path: str, metrics_obj: Any, *, expect_list: bool = False) -> dict | list | None:
    if int(resp.status_code) != 200:
        body_snip = (resp.text or "")[:800]
        biz.warn("TMDB 请求失败，状态码非 200：详情见字段。", 路径=path, status=resp.status_code, body_snip=body_snip)
        _inc_tmdb_metric(metrics_obj, "external_error_total", path, status=resp.status_code)
        return None
    try:
        data = resp.json(strict=True)
    except (HttpDecodeError, ValueError, TypeError):
        biz.detail("JSON 解析失败", 路径=path, status=resp.status_code)
        return None
    if isinstance(data, list if expect_list else dict):
        _inc_tmdb_metric(metrics_obj, "external_success_total", path)
        return data
    return None


async def _tmdb_http_get(http: AsyncHttpClient, url: str, *, params: dict[str, Any], timeout_s: float, path: str, attempt: int, metrics_obj: Any):
    t0 = time.monotonic()
    biz.detail("TMDB API 请求开始", stage="tmdb_request", 路径=path, attempt=attempt + 1)
    resp = await http.get(url, params=params, timeout=timeout_s)
    dt_ms = int((time.monotonic() - t0) * 1000)
    biz.ok("TMDB API 请求完成", 路径=path, status=resp.status_code, 耗时=dt_ms)
    _observe_tmdb_request(metrics_obj, dt_ms, path)
    return resp


class DefaultTmdbGateway(TmdbGateway):
    """TMDB gateway adapter using :class:`ports.http_client.AsyncHttpClient`."""

    def __init__(self, *, http: AsyncHttpClient, settings: Any, build_api_url: Any, timeout_s: float) -> None:
        self._http = http
        self._settings = settings
        self._build_api_url = build_api_url
        self._timeout_s = float(timeout_s)

    def _base_params(self) -> dict[str, Any] | None:
        s = self._settings
        api_key = str(getattr(s, "TMDB_API_KEY", "") or "").strip()
        if not api_key:
            return None
        lang = str(getattr(s, "TMDB_LANGUAGE", "") or "").strip()
        region = str(getattr(s, "TMDB_REGION", "") or "").strip()
        out: dict[str, Any] = {"api_key": api_key}
        if lang:
            out["language"] = lang
        if region:
            out["region"] = region
        return out

    async def get_json(self, path: str, *, params: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
        result = await self._read_json(path, params=params)
        return result if isinstance(result, dict) else None

    async def configuration_list(self, name: str) -> list[dict[str, Any]] | None:
        if name not in {"languages", "countries"}:
            raise ValueError("unknown TMDB configuration list")
        result = await self._read_json(f"/configuration/{name}", expect_list=True)
        return result if isinstance(result, list) else None

    async def _read_json(self, path: str, *, params: Mapping[str, Any] | None = None, expect_list: bool = False) -> dict | list | None:
        base_params = self._base_params()
        if base_params is None:
            biz.detail("TMDB API 密钥未配置，跳过请求", 路径=path)
            return None

        url = self._build_api_url(path)
        merged = {**base_params, **dict(params or {})}
        metrics_obj = _load_optional_metrics(path)
        last_exc: Exception | None = None

        for attempt in range(3):
            try:
                resp = await _tmdb_http_get(self._http, url, params=merged, timeout_s=self._timeout_s, path=path, attempt=attempt, metrics_obj=metrics_obj)
                return _tmdb_json_from_response(resp, path, metrics_obj, expect_list=expect_list)
            except (HttpTimeoutError, HttpRequestError) as exc:
                last_exc = exc
                await self._handle_retryable_tmdb_error(path, attempt, exc, metrics_obj)
            except Exception as exc:
                self._handle_unexpected_tmdb_error(path, exc, metrics_obj)
                return None

        biz.fail(
            "TMDB 请求重试耗尽：多次重试后仍然失败。建议：检查网络/代理连通性、TMDB API Key、以及是否触发限流；必要时降低请求频率。",
            path=path,
            error=str(last_exc),
        )
        return None

    async def _handle_retryable_tmdb_error(self, path: str, attempt: int, exc: Exception, metrics_obj: Any) -> None:
        biz.warn(
            "TMDB 请求临时失败：将自动重试。建议：如频繁出现请检查网络/代理连通性与 TMDB 限流情况。",
            path=path,
            attempt=attempt + 1,
            error=str(exc),
        )
        _inc_tmdb_metric(metrics_obj, "external_error_total", path, 错误=type(exc).__name__)
        if attempt < 2:
            await asyncio.sleep(2**attempt)

    def _handle_unexpected_tmdb_error(self, path: str, exc: Exception, metrics_obj: Any) -> None:
        biz.fail(
            "TMDB 请求发生意外错误：请求过程中抛出异常，已中止本次调用。建议：检查网络/代理、TMDB API Key 是否正确，或稍后重试。",
            path=path,
            error=str(exc),
            exc_info=True,
        )
        _inc_tmdb_metric(metrics_obj, "external_error_total", path, 错误=type(exc).__name__)

    async def search(
        self,
        media_type: str,
        *,
        query: str,
        year: int | None = None,
        first_air_date_year: int | None = None,
        page: int | None = None,
        include_adult: bool | None = None,
    ) -> dict[str, Any] | None:
        mt = str(media_type or "").lower()
        if mt not in {"movie", "tv"}:
            return None
        params: dict[str, Any] = {"query": query}
        if page is not None:
            params["page"] = int(page)
        if include_adult is not None:
            params["include_adult"] = parse_bool_flag(include_adult, default=False)
        if mt == "movie":
            if year is not None:
                params["year"] = int(year)
        else:
            # TMDB uses first_air_date_year for tv.
            if first_air_date_year is not None:
                params["first_air_date_year"] = int(first_air_date_year)
            elif year is not None:
                params["first_air_date_year"] = int(year)
        return await self.get_json(f"/search/{mt}", params=params)

    async def fetch_detail(
        self,
        media_type: str,
        tmdb_id: int | str,
        *,
        append_to_response: str | None = None,
    ) -> dict[str, Any] | None:
        mt = str(media_type or "").lower()
        if mt not in {"movie", "tv"}:
            return None
        params: dict[str, Any] = {}
        if append_to_response:
            params["append_to_response"] = str(append_to_response)
        return await self.get_json(f"/{mt}/{tmdb_id}", params=params)

    async def find_by_external_id(
        self,
        external_id: str,
        *,
        external_source: str = "imdb_id",
    ) -> dict[str, Any] | None:
        params: dict[str, Any] = {"external_source": str(external_source)}
        return await self.get_json(f"/find/{external_id}", params=params)

    async def alias_titles(self, media_type: str, tmdb_id: int | str) -> dict[str, Any] | None:
        mt = str(media_type or "").lower()
        if mt not in {"movie", "tv"}:
            return None
        # For movies the endpoint is /movie/{id}/alternative_titles.
        # For TV the endpoint is /tv/{id}/alternative_titles.
        return await self.get_json(f"/{mt}/{tmdb_id}/alternative_titles", params={})
