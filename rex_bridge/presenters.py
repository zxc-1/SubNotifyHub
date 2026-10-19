from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from .models import parse_tmdb_id

_UNSET = object()
_SAFE_HEADERS = {"www-authenticate", "retry-after", "x-trace-id"}


@dataclass(frozen=True)
class ForwardResult:
    body: dict[str, Any]
    status_code: int
    headers: dict[str, str]

    @property
    def ok(self) -> bool:
        return self.body["ok"]


def read_forward(raw: dict[str, Any] | JSONResponse) -> ForwardResult:
    headers = {}
    status_code = 200
    if isinstance(raw, JSONResponse):
        status_code = raw.status_code
        headers = {key: value for key, value in raw.headers.items() if key.lower() in _SAFE_HEADERS}
        try:
            raw = json.loads(bytes(raw.body))
        except (ValueError, TypeError) as exc:
            raise HTTPException(502, "invalid canonical response") from exc
    if not isinstance(raw, dict) or type(raw.get("ok")) is not bool:
        raise HTTPException(502, "invalid canonical response")
    if status_code >= 400 and raw["ok"]:
        raise HTTPException(502, "inconsistent canonical response")
    return ForwardResult(raw, status_code, headers)


def rex_reply(result: ForwardResult, *, data: Any = _UNSET, meta: dict | None = None) -> JSONResponse:
    body = {
        "success": result.ok,
        "message": str(result.body.get("message") or result.body.get("msg") or ""),
        "data": result.body.get("data") if data is _UNSET else data,
        "trace_id": str(result.body.get("trace_id") or ""),
    }
    if result.body.get("code"):
        body["code"] = result.body["code"]
    if meta is not None:
        body["meta"] = meta
    return JSONResponse(body, status_code=result.status_code, headers=result.headers)


def subscription_item(tmdb_id: object, fields: Mapping[str, Any]) -> dict[str, Any]:
    tid = parse_tmdb_id(tmdb_id)
    # Rex 的作品级身份不能当作上游 UUID 使用。
    item = {"id": 2 * tid + 1, "tmdbid": tid, "media_source": "themoviedb", "media_id": str(tid)}
    if fields.get("name"):
        item["name"] = str(fields["name"])
    media_type = str(fields.get("media_type") or fields.get("type") or "").strip().lower()
    label = {"movie": "电影", "电影": "电影", "tv": "电视剧", "电视剧": "电视剧"}.get(media_type)
    if label:
        item["type"] = label
    year = fields.get("year")
    if not isinstance(year, bool) and isinstance(year, (str, int)) and str(year).strip():
        item["year"] = str(year).strip()
    return item
