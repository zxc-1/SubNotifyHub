from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from crawler.db.sqlite import SQLitePool
from crawler.models.types import Candidate, CrawlJob


def _json_safe(value: Any) -> Any:
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except Exception:
        return str(value)


def _coerce_success(value: Any, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on", "success", "ok"}:
        return True
    if text in {"0", "false", "no", "n", "off", "failed", "failure", "error"}:
        return False
    return bool(value)


@dataclass(slots=True)
class DetailFetchTrace:
    source: str
    external_id: str
    detail_url: str
    step: str
    fetch_url: str
    success: bool
    page_state: str
    status: int | None
    html_len: int
    magnet_count: int
    magnet_preview: str = ""
    error: str = ""
    fetch_meta: dict[str, Any] = field(default_factory=dict)

    def compact(self) -> dict[str, Any]:
        data = asdict(self)
        data["magnet_preview"] = str(data.get("magnet_preview") or "")[:120]
        data["error"] = str(data.get("error") or "")[:800]
        return data


class DetailTraceCollector:
    def __init__(self) -> None:
        self._attempts: list[DetailFetchTrace] = []

    def record(self, trace: DetailFetchTrace) -> None:
        self._attempts.append(trace)

    def attempts(self) -> list[DetailFetchTrace]:
        return list(self._attempts)

    def as_raw(self) -> dict[str, Any]:
        return {"detail_fetch_attempts": [trace.compact() for trace in self._attempts]}


def get_detail_trace_collector(ctx: dict[str, Any]) -> DetailTraceCollector:
    existing = ctx.get("detail_trace_collector")
    if isinstance(existing, DetailTraceCollector):
        return existing
    collector = DetailTraceCollector()
    ctx["detail_trace_collector"] = collector
    return collector


def record_detail_fetch_attempt(
    ctx: dict[str, Any],
    *,
    source: str,
    external_id: str,
    detail_url: str,
    step: str,
    fetch_url: str,
    html: str,
    magnets: list[str] | None,
    fetch_meta: dict[str, Any] | None,
    error: str = "",
) -> None:
    meta = {str(key): _json_safe(value) for key, value in dict(fetch_meta or {}).items() if str(key)}
    magnet_list = [str(magnet or "") for magnet in (magnets or []) if str(magnet or "")]
    collector = get_detail_trace_collector(ctx)
    status_raw = meta.get("status")
    status = int(status_raw) if str(status_raw or "").isdigit() else None
    collector.record(
        DetailFetchTrace(
            source=str(source or ""),
            external_id=str(external_id or ""),
            detail_url=str(detail_url or ""),
            step=str(step or "detail"),
            fetch_url=str(fetch_url or ""),
            success=_coerce_success(meta.get("success"), default=not bool(error)),
            page_state=str(meta.get("blocker") or meta.get("page_state") or ""),
            status=status,
            html_len=len(str(html or "")),
            magnet_count=len(magnet_list),
            magnet_preview=(magnet_list[0][:120] if magnet_list else ""),
            error=str(error or ""),
            fetch_meta=meta,
        )
    )


async def persist_detail_trace(
    pool: SQLitePool,
    *,
    job: CrawlJob,
    candidate: Candidate,
    collector: DetailTraceCollector | None,
) -> None:
    if collector is None:
        return

    for trace in collector.attempts():
        await pool.execute(
            """
            INSERT INTO crawler.detail_fetch_attempts
              (run_id, job_id, source, external_id, detail_url, step, fetch_url,
               success, page_state, status, html_len, magnet_count, magnet_preview, error, fetch_meta)
            VALUES
              ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)
            """,
            str(job.run_id or "").strip() or None,
            str(job.id or "").strip() or None,
            str(trace.source or job.source or "").strip(),
            str(trace.external_id or candidate.external_id or "").strip() or None,
            str(trace.detail_url or candidate.detail_url or "").strip() or None,
            str(trace.step or "detail").strip(),
            str(trace.fetch_url or "").strip() or None,
            bool(trace.success),
            str(trace.page_state or "").strip() or None,
            trace.status,
            int(trace.html_len or 0),
            int(trace.magnet_count or 0),
            str(trace.magnet_preview or "")[:120] or None,
            str(trace.error or "")[:800] or None,
            json.dumps({str(key): _json_safe(value) for key, value in dict(trace.fetch_meta or {}).items()}, ensure_ascii=False),
        )
