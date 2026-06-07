from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlparse

from crawler.fetchers.http import HttpFetcher

from .constants import HTTP_MODE, STEALTH_MODE
from .gateway import PageGateway
from .models import AssetRequest, AssetSnapshot


def _host_matches(cookie_domain: str, host: str) -> bool:
    dom = str(cookie_domain or "").strip().lstrip(".").lower()
    tgt = str(host or "").strip().lstrip(".").lower()
    if not dom or not tgt:
        return False
    return dom == tgt or tgt.endswith("." + dom)


def _cookie_dict_from_bundle(bundle: dict[str, Any] | None, *, host: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for cookie in list((bundle or {}).get("cookies") or []):
        if not isinstance(cookie, dict):
            continue
        name = str(cookie.get("name") or "").strip()
        if not name:
            continue
        domain = str(cookie.get("domain") or "").strip()
        if domain and not _host_matches(domain, host):
            continue
        out[name] = str(cookie.get("value") or "")
    return out


@dataclass(slots=True)
class _AssetSessionUsage:
    session_key: str
    mode: str
    uses: int = 0


class AssetService:
    def __init__(
        self,
        *,
        page_gateway: PageGateway,
        http_fetcher_factory: Callable[..., HttpFetcher] | None = None,
    ) -> None:
        self.page_gateway = page_gateway
        self._http_fetcher_factory = http_fetcher_factory or HttpFetcher
        self._totals: dict[str, int] = defaultdict(int)
        self._session_usage: dict[tuple[str, str], _AssetSessionUsage] = {}

    async def fetch(self, request: AssetRequest) -> AssetSnapshot:
        self._totals["total"] += 1
        if request.prefer_session and request.session_key:
            snapshot = await self._fetch_with_session(request)
            if snapshot.ok:
                self._totals["success"] += 1
                return snapshot
        snapshot = await self._fetch_via_http(request, cookie_bundle=None)
        if snapshot.ok:
            self._totals["success"] += 1
        return snapshot

    async def _fetch_with_session(self, request: AssetRequest) -> AssetSnapshot:
        bundle = self.page_gateway.export_state_bundle(request.session_key or "", backend_name=request.stealth_backend)
        client = self.page_gateway.get_session_client(request.session_key or "", backend_name=request.stealth_backend)
        mode = str((bundle or {}).get("mode") or HTTP_MODE)
        if client is not None:
            context = client.get("context") if isinstance(client, dict) else None
            request_api = getattr(context, "request", None)
            if request_api is not None and hasattr(request_api, "get"):
                headers = self._request_headers(request)
                timeout_ms = int(request.timeout_ms or 60_000)
                response = await request_api.get(request.url, timeout=timeout_ms, headers=headers or None)
                try:
                    ok = bool(getattr(response, "ok", False))
                    raw_status = getattr(response, "status", None)
                    status = int(raw_status) if raw_status is not None else None
                    if not ok:
                        return AssetSnapshot(
                            ok=False,
                            mode=STEALTH_MODE,
                            status=status,
                            content_type=None,
                            body=None,
                            final_url=str(getattr(response, "url", request.url) or request.url),
                            metadata={"transport": "context_request"},
                            errors=[f"http_{status or 'unknown'}"],
                        )
                    body = await response.body()
                    headers_map = getattr(response, "headers", None)
                    content_type = None
                    if isinstance(headers_map, dict):
                        content_type = str(headers_map.get("content-type") or "").strip() or None
                    self._record_session_use(request.session_key or "", STEALTH_MODE)
                    return AssetSnapshot(
                        ok=True,
                        mode=STEALTH_MODE,
                        status=status or 200,
                        content_type=content_type,
                        body=body,
                        final_url=str(getattr(response, "url", request.url) or request.url),
                        metadata={"transport": "context_request"},
                        errors=[],
                    )
                finally:
                    dispose = getattr(response, "dispose", None)
                    if callable(dispose):
                        await dispose()
        if isinstance(bundle, dict):
            snapshot = await self._fetch_via_http(request, cookie_bundle=bundle)
            if snapshot.ok:
                self._record_session_use(request.session_key or "", mode)
            return snapshot
        return AssetSnapshot(
            ok=False,
            mode=HTTP_MODE,
            status=None,
            content_type=None,
            body=None,
            final_url=request.url,
            metadata={"transport": "missing_session"},
            errors=["missing_session"],
        )

    async def _fetch_via_http(self, request: AssetRequest, *, cookie_bundle: dict[str, Any] | None) -> AssetSnapshot:
        host = (urlparse(request.url).hostname or "").strip().lower()
        base_ctx = getattr(self.page_gateway, "base_ctx", {}) or {}
        cookies = _cookie_dict_from_bundle(cookie_bundle, host=host)
        extra_cookies = request.metadata.get("cookies") if isinstance(request.metadata, dict) else None
        if isinstance(extra_cookies, dict):
            cookies.update({str(key): str(value) for key, value in extra_cookies.items() if str(key).strip()})
        user_agent = str((cookie_bundle or {}).get("user_agent") or base_ctx.get("network_user_agent") or "").strip() or None
        proxy_url = str(base_ctx.get("network_proxy_url") or "").strip() or None
        timeout_s = float((request.timeout_ms or 0) / 1000.0) if request.timeout_ms else float(base_ctx.get("network_timeout_s") or 25.0)
        fetcher = self._http_fetcher_factory(user_agent=user_agent, proxy_url=proxy_url, timeout_s=timeout_s)
        response = await fetcher.get_bytes_response(
            request.url,
            headers=self._request_headers(request) or None,
            cookies=cookies or None,
            timeout=timeout_s,
        )
        status = int(response.status) if response.status is not None else None
        headers_map = dict(response.headers or {})
        content_type = str(headers_map.get("content-type") or headers_map.get("Content-Type") or "").strip() or None
        ok = status is not None and 200 <= status < 300
        return AssetSnapshot(
            ok=ok,
            mode=HTTP_MODE,
            status=status,
            content_type=content_type,
            body=response.body,
            final_url=str(response.final_url or request.url),
            metadata={"transport": "http", "cookies_used": sorted(cookies.keys())},
            errors=[] if ok else [f"http_{status or 'unknown'}"],
        )

    @staticmethod
    def _request_headers(request: AssetRequest) -> dict[str, str]:
        headers = {str(key): str(value) for key, value in dict(request.extra_headers or {}).items() if str(key).strip()}
        if request.referer:
            headers.setdefault("Referer", request.referer)
        return headers

    def _record_session_use(self, session_key: str, mode: str) -> None:
        key = (session_key, mode)
        usage = self._session_usage.get(key)
        if usage is None:
            usage = _AssetSessionUsage(session_key=session_key, mode=mode)
            self._session_usage[key] = usage
        usage.uses += 1

    def report(self) -> dict[str, Any]:
        total = int(self._totals.get("total") or 0)
        success = int(self._totals.get("success") or 0)
        return {
            "metrics": {
                "totals": {
                    "total": total,
                    "success": success,
                    "success_rate": round(success / total, 4) if total else 0.0,
                }
            },
            "sessions": [
                {
                    "session_key": usage.session_key,
                    "mode": usage.mode,
                    "uses": usage.uses,
                }
                for usage in self._session_usage.values()
            ],
        }

    async def close(self) -> None:
        return None


asset_service: AssetService | None = None


def get_or_create_asset_service(ctx: dict[str, Any]) -> AssetService:
    from .service import get_or_create_page_service

    current = ctx.get("web_access_asset_service")
    if isinstance(current, AssetService):
        return current
    page_service = get_or_create_page_service(ctx)
    service = AssetService(page_gateway=page_service.gateway)
    ctx["web_access_asset_service"] = service
    return service
