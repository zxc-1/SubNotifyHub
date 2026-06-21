from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CrawlerLoopRuntime:
    enabled: bool
    poll_interval_ms: int


@dataclass(slots=True)
class DeliveryLoopContext:
    loop_name: str
    pool: Any
    ctx: dict[str, Any]
    logger: Any
    stop_event: Any
    poll_interval_ms: int
    worker_id: str
    runtime: CrawlerLoopRuntime


@dataclass(frozen=True)
class JobResultSummary:
    candidates: int = 0
    saved: int = 0
    detail_enqueued: int = 0
    skipped: bool = False
    reason: str = ""


_RUNTIME_CTX_FIELDS: tuple[tuple[str, str, Any], ...] = (
    ("t66y_sections", "t66y_sections", tuple),
    ("x1080x_sections", "x1080x_sections", tuple),
    ("x1080x_base_url", "x1080x_base_url", str),
    ("x1080x_fid", "x1080x_fid", int),
    ("x1080x_page_limit", "x1080x_page_limit", int),
    ("web_access_enabled", "web_access_enabled", bool),
    ("web_access_timeout_s", "web_access_timeout_s", float),
    ("web_access_max_attempts", "web_access_max_attempts", int),
    ("web_access_session_ttl_s", "web_access_session_ttl_s", float),
    ("web_access_preheat_enabled", "web_access_preheat_enabled", bool),
    ("web_access_preheat_interval_s", "web_access_preheat_interval_s", float),
    ("crawler_circuit_fail_threshold", "circuit_fail_threshold", int),
    ("crawler_circuit_cool_down_s", "circuit_cool_down_s", float),
    ("crawler_circuit_cool_down_jitter_s", "circuit_cool_down_jitter_s", float),
    ("network_user_agent", "network_user_agent", str),
    ("network_proxy_url", "network_proxy_url", str),
    ("network_timeout_s", "network_timeout_s", int),
    ("network_locale", "network_locale", str),
    ("network_timezone_id", "network_timezone_id", str),
    ("browser_type", "browser_type", str),
    ("heartbeat_interval_s", "heartbeat_interval_s", int),
    ("job_stale_timeout_s", "job_stale_timeout_s", int),
    ("delivery_stale_timeout_s", "delivery_stale_timeout_s", int),
    ("reaper_interval_s", "reaper_interval_s", int),
    ("sehuatang_page_limit", "sehuatang_page_limit", int),
)


def _settings_bool(value: object, *, default: bool = True) -> bool:
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
        return bool(default)
    if value is None:
        return bool(default)
    return bool(value)


def _coerce_discover_mode(value: Any) -> str:
    text = str(value or "").strip()
    return text or "stop_tid"


def _int_or_default(value: Any, default: int = 0) -> int:
    try:
        return int(value or default)
    except (TypeError, ValueError):
        return int(default)


def reload_worker_runtime(ctx: dict[str, Any], *, cfg: Any, poll_interval_ms: int) -> CrawlerLoopRuntime:
    for key, attr, caster in _RUNTIME_CTX_FIELDS:
        ctx[key] = caster(getattr(cfg, attr))
    ctx["sehuatang_discover_mode"] = _coerce_discover_mode(getattr(cfg, "sehuatang_discover_mode", ""))
    return CrawlerLoopRuntime(
        enabled=_settings_bool(getattr(cfg, "enabled", True), default=True),
        poll_interval_ms=_int_or_default(getattr(cfg, "poll_interval_ms", poll_interval_ms), poll_interval_ms),
    )


def build_job_result_summary(result: Any) -> JobResultSummary:
    if not isinstance(result, dict):
        return JobResultSummary()
    return JobResultSummary(
        candidates=_int_or_default(result.get("candidates")),
        saved=_int_or_default(result.get("saved")),
        detail_enqueued=_int_or_default(result.get("detail_enqueued")),
        skipped=bool(result.get("skipped")),
        reason=str(result.get("reason") or ""),
    )


def parse_delivery_progress(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return max(0, min(100, int(value)))
    text = str(value).strip().rstrip("%")
    if text.isdigit():
        return max(0, min(100, int(text)))
    return None


def map_115_remote_status(raw_status: object, progress: int | None) -> str:
    if isinstance(raw_status, (int, float)):
        numeric = int(raw_status)
        if numeric <= 0:
            return "pending"
        if numeric == 1:
            return "running"
        if numeric == 2:
            return "success"
        if numeric == 3:
            return "failed"
    if isinstance(raw_status, str):
        lowered = raw_status.strip().lower()
        if any(token in lowered for token in ("finish", "done", "complete", "success")):
            return "success"
        if any(token in lowered for token in ("fail", "error")):
            return "failed"
        if any(token in lowered for token in ("download", "run", "doing")):
            return "running"
        if any(token in lowered for token in ("wait", "queue", "pend")):
            return "pending"
    if progress is not None and progress >= 100:
        return "success"
    return "unknown"


def extract_115_task_items(resp: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(resp, dict):
        return []
    data = resp.get("data")
    if isinstance(data, dict):
        for key in ("tasks", "task", "list", "items", "data"):
            value = data.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    for key in ("tasks", "list", "items"):
        value = resp.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


def hash_token_bytes(value: str) -> bytes | None:
    token = str(value or "").strip()
    if not token:
        return None
    lowered = token.lower()
    if len(lowered) == 40 and all(char in "0123456789abcdef" for char in lowered):
        try:
            return bytes.fromhex(lowered)
        except ValueError:
            return None
    if len(token) == 32:
        padding = "=" * ((8 - (len(token) % 8)) % 8)
        try:
            return base64.b32decode(token.upper() + padding)
        except (ValueError, base64.binascii.Error):
            return None
    return None


def delivery_backoff_seconds(attempt: int, *, base: int) -> int:
    return int(min(base * (2 ** max(0, attempt)), 600))
