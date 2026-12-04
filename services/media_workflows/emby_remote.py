import json
import re
from hashlib import sha256
from typing import Literal, get_args
from urllib.parse import urlencode, urlsplit

import httpx

from domain.media_workflows.errors import MediaWorkflowError

EmbyEvent = Literal["library.new", "playback.start", "playback.stop", "playback.pause", "item.rate", "user.authenticated", "user.authenticationfailed"]
EVENTS = get_args(EmbyEvent)
DEFAULT_EVENTS = EVENTS[:4]
DELETE_EVENTS = {"library.deleted", "deep.delete"}


def proxy_fingerprint(row, endpoint_fingerprint: str):
    """Identify a proxy listener configuration; the endpoint part changes when the integration URL or key changes."""
    policy = json.loads(row["policy_json"])
    identity = [row["server_id"], endpoint_fingerprint, bool(row["enabled"]), policy.get("proxy_port")]
    return sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()


def server_url(value: str) -> str:
    try:
        url = urlsplit(value)
        valid = url.scheme in {"http", "https"} and url.hostname and url.username is None and not url.query and not url.fragment
        _ = url.port
    except ValueError:
        valid = False
    if not valid or any(c.isspace() or c == "\\" or ord(c) < 32 for c in value):
        raise MediaWorkflowError("VALIDATION_ERROR", "Emby 地址必须是无凭据的 HTTP(S) 服务地址")
    return value.rstrip("/")


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,200}", value))


async def fetch(url, api_key, path, *, missing_ok=False):
    from core.http import get_http_client

    client = await get_http_client()
    try:
        response = await client.get(url + path, headers={"X-Emby-Token": api_key}, follow_redirects=False, timeout=10)
        try:
            if response.status_code == 404 and missing_ok:
                return None
            response.raise_for_status()
            document = response.json()
            if not isinstance(document, dict):
                raise ValueError
            return document
        finally:
            await response.aclose()
    except (httpx.HTTPError, ValueError):
        raise MediaWorkflowError("UPSTREAM_ERROR", "无法读取 Emby 服务器信息", retryable=True) from None


async def server_identity(url, api_key):
    data = await fetch(url, api_key, "/System/Info")
    if not valid_id(data.get("Id")):
        raise MediaWorkflowError("UPSTREAM_ERROR", "Emby 未返回有效的服务器 ID")
    return data["Id"]


async def server_item(url, api_key, item_id):
    if not valid_id(item_id):
        raise MediaWorkflowError("VALIDATION_ERROR", "Emby 媒体条目 ID 无效")
    data = await fetch(url, api_key, "/Items/" + item_id, missing_ok=True)
    if data is not None and str(data.get("Id") or "") != item_id:
        raise MediaWorkflowError("UPSTREAM_ERROR", "Emby 返回的条目不匹配")
    return data


async def server_items(url, api_key):
    items, identifiers = [], set()
    total = None
    while True:
        query = urlencode({"Recursive": "true", "Fields": "Path,MediaSources", "StartIndex": len(items), "Limit": 200})
        page = await fetch(url, api_key, "/Items?" + query)
        entries, count = page.get("Items"), page.get("TotalRecordCount")
        if not isinstance(entries, list) or type(count) is not int or count < 0 or total is not None and total != count:
            raise MediaWorkflowError("UPSTREAM_ERROR", "Emby 媒体清单分页发生变化，请重新同步", retryable=True)
        total = count
        if len(items) + len(entries) > total or not entries and len(items) < total:
            raise MediaWorkflowError("UPSTREAM_ERROR", "Emby 媒体清单分页不完整", retryable=True)
        for item in entries:
            item_id = str(item.get("Id") or "") if isinstance(item, dict) else ""
            if not valid_id(item_id) or item_id in identifiers:
                raise MediaWorkflowError("UPSTREAM_ERROR", "Emby 媒体清单包含无效或重复条目", retryable=True)
            identifiers.add(item_id)
            items.append(item)
        if len(items) == total:
            return items
