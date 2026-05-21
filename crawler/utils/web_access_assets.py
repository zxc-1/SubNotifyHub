from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from crawler.utils.anti_bot import looks_like_challenge
from crawler.utils.page_signals import detect_login_wall
from web_access.asset_service import get_or_create_asset_service
from web_access.models import AssetRequest, AssetSnapshot


def page_session_key(source: str, url: str) -> str:
    host = (urlparse(str(url or "")).hostname or "").strip().lower() or "site"
    return f"{str(source or '').strip() or 'crawler'}:{host}"


def asset_snapshot_meta(
    snapshot: AssetSnapshot,
    *,
    url: str,
    session_key: str | None,
) -> dict[str, Any]:
    meta = dict(snapshot.metadata or {})
    body_text = ""
    if snapshot.body:
        try:
            body_text = snapshot.body.decode("utf-8")
        except UnicodeDecodeError:
            body_text = snapshot.body.decode("latin-1", errors="ignore")
    blocker = str(meta.get("blocker") or meta.get("page_state") or "").strip()
    signals = list(meta.get("signals") or snapshot.errors or [])
    if not blocker and snapshot.ok and body_text:
        lowered_url = str(url or "").lower()
        if "rmdown.com" in lowered_url and looks_like_challenge(body_text):
            blocker = "challenge"
            signals = [*signals, "challenge_page"]
        elif "rmdown.com" in lowered_url and detect_login_wall(body_text):
            blocker = "login_wall"
            signals = [*signals, "login_wall"]
    meta.setdefault("fetcher", "web_access_asset")
    meta.setdefault("chain", "web_access_asset")
    meta.setdefault("session_key", session_key)
    meta.setdefault("status", snapshot.status)
    meta.setdefault("success", snapshot.ok if not blocker else False)
    meta.setdefault("blocker", blocker or ("success" if snapshot.ok else "asset_fetch_failed"))
    meta.setdefault("page_state", blocker or ("success" if snapshot.ok else "asset_fetch_failed"))
    meta.setdefault("signals", signals)
    meta.setdefault("final_url", snapshot.final_url or url)
    meta.setdefault("mode", snapshot.mode)
    meta.setdefault("content_type", snapshot.content_type)
    meta.setdefault("asset_transport", meta.get("transport") or snapshot.mode)
    return meta


async def fetch_asset_bytes(
    ctx: dict[str, Any],
    *,
    source: str,
    url: str,
    purpose: str,
    referer: str | None = None,
    session_key: str | None = None,
    metadata: dict[str, Any] | None = None,
    timeout_ms: int | None = None,
) -> tuple[bytes, dict[str, Any]]:
    resolved_session_key = (session_key or page_session_key(source, url)).strip() or None
    asset_service = get_or_create_asset_service(ctx if isinstance(ctx, dict) else {})
    snapshot = await asset_service.fetch(
        AssetRequest(
            source=source,
            url=url,
            purpose=purpose,
            referer=referer,
            session_key=resolved_session_key,
            timeout_ms=timeout_ms,
            prefer_session=bool(resolved_session_key or referer),
            metadata=dict(metadata or {}),
        )
    )
    return snapshot.body or b"", asset_snapshot_meta(snapshot, url=url, session_key=resolved_session_key)
