#!/usr/bin/env python3
# ruff: noqa: E402
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from web_access.models import PageRequest, PageSnapshot

if TYPE_CHECKING:
    from web_access.service import GatewayService


def _optional_text(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def _parse_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    if not text:
        return None
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return None


def _parse_scalar(value: str) -> Any:
    text = str(value or "").strip()
    if not text:
        return ""
    lowered = text.lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if lowered in {"null", "none"}:
        return None
    try:
        if text.startswith("{") or text.startswith("["):
            return json.loads(text)
    except json.JSONDecodeError:
        pass
    try:
        if "." in text:
            return float(text)
        return int(text)
    except ValueError:
        return text


def parse_key_value_pairs(values: Iterable[str] | None) -> dict[str, Any]:
    pairs: dict[str, Any] = {}
    for raw in values or []:
        text = str(raw or "").strip()
        if not text or "=" not in text:
            continue
        key, value = text.split("=", 1)
        name = key.strip()
        if not name:
            continue
        pairs[name] = _parse_scalar(value)
    return pairs


def add_common_request_arguments(parser: argparse.ArgumentParser, *, url_positional: bool = True) -> None:
    if url_positional:
        parser.add_argument("url", type=str, help="Target page URL")
    parser.add_argument("--source", required=True, type=str, help="Crawler source name")
    parser.add_argument("--purpose", required=True, type=str, help="Request purpose, e.g. list/detail")
    parser.add_argument("--referer", type=str, default="", help="Optional Referer header")
    parser.add_argument("--session-key", type=str, default="", help="Session key for reuse")
    parser.add_argument("--wait-selector", type=str, default="", help="Optional wait selector")
    parser.add_argument("--force-mode", choices=("http", "stealth"), default="", help="Force gateway mode")
    parser.add_argument("--stealth-backend", type=str, default="", help="Optional explicit stealth backend")
    parser.add_argument("--timeout-ms", type=int, default=0, help="Request timeout in milliseconds")
    parser.add_argument("--require-visible-text", action="store_true", help="Require visible text when evaluating page quality")
    parser.add_argument("--no-cache", action="store_true", help="Disable request cache for this run")
    parser.add_argument(
        "--runtime-hint",
        action="append",
        default=[],
        help="Runtime hint override, format key=value, repeatable",
    )
    parser.add_argument(
        "--metadata",
        action="append",
        default=[],
        help="Request metadata override, format key=value, repeatable",
    )


def add_runtime_override_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--browser-type", type=str, default="", help="Override runtime browser type")
    parser.add_argument("--proxy-url", type=str, default="", help="Override runtime proxy URL")
    parser.add_argument("--network-user-agent", type=str, default="", help="Override runtime network User-Agent")
    parser.add_argument("--network-timeout-s", type=float, default=0.0, help="Override runtime network timeout seconds")
    parser.add_argument("--browser-headless", choices=("true", "false"), default="", help="Override browser headless mode")
    parser.add_argument("--json", action="store_true", help="Emit compact JSON")
    parser.add_argument("--output", type=str, default="", help="Write report to file path")


def runtime_overrides_from_args(args: argparse.Namespace) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    if _optional_text(getattr(args, "browser_type", "")):
        overrides["browser_type"] = str(args.browser_type).strip().lower()
    if _optional_text(getattr(args, "proxy_url", "")):
        overrides["network_proxy_url"] = str(args.proxy_url).strip()
    if _optional_text(getattr(args, "network_user_agent", "")):
        overrides["network_user_agent"] = str(args.network_user_agent).strip()
    if float(getattr(args, "network_timeout_s", 0.0) or 0.0) > 0:
        overrides["network_timeout_s"] = float(args.network_timeout_s)
    raw_browser_headless = _optional_text(getattr(args, "browser_headless", ""))
    if raw_browser_headless is not None:
        parsed = _parse_bool(raw_browser_headless)
        if parsed is not None:
            overrides["browser_headless"] = parsed
    return overrides


def load_runtime_ctx(*, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    from crawler.config import load_crawler_config

    cfg = load_crawler_config()
    ctx: dict[str, Any] = {
        "web_access_enabled": bool(cfg.web_access_enabled),
        "web_access_timeout_s": float(cfg.web_access_timeout_s),
        "web_access_max_attempts": int(cfg.web_access_max_attempts),
        "web_access_session_ttl_s": float(cfg.web_access_session_ttl_s),
        "web_access_preheat_enabled": bool(cfg.web_access_preheat_enabled),
        "web_access_preheat_interval_s": float(cfg.web_access_preheat_interval_s),
        "network_user_agent": cfg.network_user_agent,
        "network_proxy_url": cfg.network_proxy_url,
        "network_timeout_s": int(cfg.network_timeout_s),
        "network_locale": cfg.network_locale,
        "network_timezone_id": cfg.network_timezone_id,
        "browser_type": cfg.browser_type,
    }
    ctx.update({key: value for key, value in dict(overrides or {}).items() if value is not None})
    return ctx


def create_page_service(*, overrides: dict[str, Any] | None = None) -> GatewayService:
    from web_access.gateway import PageGateway
    from web_access.service import GatewayService

    return GatewayService(PageGateway(base_ctx=load_runtime_ctx(overrides=overrides)))


def namespace_to_request(args: argparse.Namespace) -> PageRequest:
    return PageRequest(
        source=str(args.source).strip(),
        url=str(args.url).strip(),
        purpose=str(args.purpose).strip(),
        referer=_optional_text(getattr(args, "referer", "")),
        session_key=_optional_text(getattr(args, "session_key", "")),
        wait_selector=_optional_text(getattr(args, "wait_selector", "")),
        force_mode=_optional_text(getattr(args, "force_mode", "")),
        timeout_ms=int(args.timeout_ms) if int(getattr(args, "timeout_ms", 0) or 0) > 0 else None,
        allow_cache=not bool(getattr(args, "no_cache", False)),
        require_visible_text=bool(getattr(args, "require_visible_text", False)),
        metadata=parse_key_value_pairs(getattr(args, "metadata", [])),
        runtime_hints=parse_key_value_pairs(getattr(args, "runtime_hint", [])),
        stealth_backend=_optional_text(getattr(args, "stealth_backend", "")),
    )


def merge_case(defaults: dict[str, Any], raw_case: dict[str, Any], *, index: int) -> dict[str, Any]:
    merged = dict(defaults)
    for nested_key in ("metadata", "runtime_hints", "extra_headers"):
        nested_default = dict(defaults.get(nested_key) or {})
        nested_case = dict(raw_case.get(nested_key) or {})
        if nested_default or nested_case:
            merged[nested_key] = {**nested_default, **nested_case}
    merged.update({key: value for key, value in raw_case.items() if key not in {"metadata", "runtime_hints", "extra_headers"}})
    merged["name"] = str(merged.get("name") or f"case_{index}")
    return merged


def mapping_to_request(data: dict[str, Any]) -> PageRequest:
    return PageRequest(
        source=str(data.get("source") or "").strip(),
        url=str(data.get("url") or "").strip(),
        purpose=str(data.get("purpose") or "").strip(),
        referer=_optional_text(data.get("referer")),
        session_key=_optional_text(data.get("session_key")),
        wait_selector=_optional_text(data.get("wait_selector")),
        force_mode=_optional_text(data.get("force_mode")),
        timeout_ms=int(data["timeout_ms"]) if data.get("timeout_ms") not in (None, "", 0) else None,
        allow_cache=bool(data.get("allow_cache", True)),
        require_visible_text=bool(data.get("require_visible_text", False)),
        extra_headers={str(k): str(v) for k, v in dict(data.get("extra_headers") or {}).items() if str(k).strip()},
        metadata=dict(data.get("metadata") or {}),
        runtime_hints=dict(data.get("runtime_hints") or {}),
        stealth_backend=_optional_text(data.get("stealth_backend")),
    )


def load_structured_file(path: str | Path) -> Any:
    file_path = Path(path)
    raw = file_path.read_text(encoding="utf-8")
    if file_path.suffix.lower() == ".json":
        return json.loads(raw)
    return yaml.safe_load(raw)


def percentile(values: Iterable[float], q: float) -> float:
    sample = sorted(float(value) for value in values)
    if not sample:
        return 0.0
    if len(sample) == 1:
        return round(sample[0], 3)
    idx = round((len(sample) - 1) * q)
    idx = max(0, min(int(idx), len(sample) - 1))
    return round(sample[idx], 3)


def _json_safe(value: Any, *, max_items: int = 50, max_str_len: int = 2000) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:max_str_len]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= max_items:
                out["__truncated__"] = True
                break
            out[str(key)] = _json_safe(item, max_items=max_items, max_str_len=max_str_len)
        return out
    if isinstance(value, (list, tuple, set)):
        seq = list(value)
        clipped = [_json_safe(item, max_items=max_items, max_str_len=max_str_len) for item in seq[:max_items]]
        if len(seq) > max_items:
            clipped.append({"__truncated__": True, "original_len": len(seq)})
        return clipped
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except Exception:
        return repr(value)[:max_str_len]


def snapshot_result_dict(snapshot: PageSnapshot, *, elapsed_ms: float | None = None) -> dict[str, Any]:
    metadata = dict(snapshot.metadata or {})
    timing_total_ms = metadata.get("timing_total_ms")
    if timing_total_ms in (None, "") and elapsed_ms is not None:
        timing_total_ms = round(float(elapsed_ms), 3)
    return {
        "ok": bool(snapshot.ok),
        "mode": str(snapshot.mode or ""),
        "page_state": str(snapshot.page_state or ""),
        "status": snapshot.status,
        "final_url": snapshot.final_url,
        "timing_total_ms": timing_total_ms,
        "stealth_backend": metadata.get("stealth_backend"),
        "challenge_seen_in_chain": bool(metadata.get("challenge_seen_in_chain")),
        "fallback_reason": metadata.get("fallback_reason"),
        "solver_name": metadata.get("solver_name"),
        "solver_ok": metadata.get("solver_ok"),
        "solver_stage": metadata.get("solver_stage"),
        "solver_failure_reason": metadata.get("solver_failure_reason"),
        "solver_replay_count": metadata.get("solver_replay_count"),
        "solver_trace": _json_safe(metadata.get("solver_trace")),
        "challenge_kind": metadata.get("challenge_kind"),
        "page_transport_chain": _json_safe(list(metadata.get("page_transport_chain") or [])),
        "http_retry_count": metadata.get("http_retry_count"),
        "attempt_index": metadata.get("attempt_index"),
        "backend_attempt_index": metadata.get("backend_attempt_index"),
        "policy_name": metadata.get("policy_name"),
        "errors": list(snapshot.errors or []),
    }


def dump_report(payload: dict[str, Any], *, compact_json: bool, output_path: str = "") -> None:
    serialized = json.dumps(payload, ensure_ascii=False, indent=None if compact_json else 2, sort_keys=False)
    if str(output_path or "").strip():
        Path(output_path).write_text(serialized + "\n", encoding="utf-8")
    print(serialized)
