"""Replay dead-letter records back into the webhook endpoint.

This is an operator tool for best-effort recovery after outages.

Example:
  python -m tools.replay_deadletter --file /data/deadletter/notify_deadletter_20260101.jsonl \
      --endpoint http://127.0.0.1:8080/emby/webhook --token "$WEBHOOK_SECRET" --limit 50
  python -m tools.replay_deadletter --apply --file /data/deadletter/notify_deadletter_20260101.jsonl \
      --endpoint http://127.0.0.1:8080/emby/webhook --token "$WEBHOOK_SECRET" --limit 50

Notes:
  - Default mode is preview only; pass --apply to send webhook POST requests.
  - The dead-letter payload may be truncated if it contained huge strings; this tool
    replays what is recorded.
  - If WEBHOOK_ALLOWED_IPS is configured, replays must come from an allowed IP.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

import httpx

from core.exceptions import safe_call
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


@safe_call(catch=(json.JSONDecodeError, TypeError), default=None, log_level="debug")
def _parse_json_line(line: str) -> Dict[str, Any] | None:
    """安全解析 JSON 行。"""
    obj = json.loads(line)
    if isinstance(obj, dict):
        return obj
    return None


def _iter_jsonl(path: Path) -> Iterable[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = (line or "").strip()
            if not line:
                continue
            obj = _parse_json_line(line)
            if obj is not None:
                yield obj


@safe_call(catch=(ValueError, TypeError), default=0, log_level="debug")
def _parse_ts(rec: Dict[str, Any]) -> int:
    """安全解析时间戳。"""
    return int(rec.get("ts") or 0)


def _match(rec: Dict[str, Any], *, reason: Optional[str], trace_id: Optional[str], since_ts: Optional[int]) -> bool:
    if reason and str(rec.get("reason") or "") != reason:
        return False
    if trace_id and str(rec.get("trace_id") or "") != trace_id:
        return False
    if since_ts is not None:
        ts = _parse_ts(rec)
        if ts < since_ts:
            return False
    return True


def _build_url(endpoint: str, token: Optional[str]) -> str:
    ep = (endpoint or "").strip()
    if not ep:
        raise SystemExit("--endpoint is required")
    if token:
        sep = "&" if "?" in ep else "?"
        return f"{ep}{sep}token={token}"
    return ep


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Replay notify_deadletter_*.jsonl records to webhook")
    p.add_argument("--file", required=True, help="path to notify_deadletter_*.jsonl")
    p.add_argument("--endpoint", default="http://127.0.0.1:8080/emby/webhook", help="webhook endpoint")
    p.add_argument("--token", default=None, help="WEBHOOK_SECRET token (query param)")
    p.add_argument("--reason", default=None, help="filter by reason")
    p.add_argument("--trace-id", default=None, help="filter by trace_id")
    p.add_argument("--since", type=int, default=None, help="filter by ts >= since (unix seconds)")
    p.add_argument("--limit", type=int, default=100, help="max matching records to inspect or replay")
    p.add_argument("--sleep", type=float, default=0.0, help="sleep seconds between requests")
    p.add_argument("--timeout", type=float, default=10.0, help="per request timeout seconds")
    p.add_argument("--apply", action="store_true", help="send matched payloads to the webhook endpoint")
    args = p.parse_args(argv)

    path = Path(args.file)
    if not path.exists():
        raise SystemExit(f"file not found: {path}")

    url = _build_url(args.endpoint, args.token) if args.apply else ""
    sent = 0
    failed = 0
    matched = 0

    if not args.apply:
        for rec in _iter_jsonl(path):
            if not _match(rec, reason=args.reason, trace_id=args.trace_id, since_ts=args.since):
                continue

            payload = rec.get("payload")
            if not isinstance(payload, dict):
                continue
            matched += 1
            if matched >= int(args.limit or 0):
                break
        sys.stdout.write(f"preview matched={matched} apply=false\n")
        return 0

    with httpx.Client(timeout=args.timeout) as client:
        for rec in _iter_jsonl(path):
            if not _match(rec, reason=args.reason, trace_id=args.trace_id, since_ts=args.since):
                continue

            payload = rec.get("payload")
            if not isinstance(payload, dict):
                continue
            try:
                r = client.post(url, json=payload)
                if 200 <= r.status_code < 300:
                    sent += 1
                else:
                    failed += 1
                    sys.stderr.write(f"replay failed status={r.status_code} reason={rec.get('reason')} trace_id={rec.get('trace_id')}\n")
            except Exception as e:
                failed += 1
                sys.stderr.write(f"replay exception: {type(e).__name__}: {e}\n")

            if args.sleep > 0:
                time.sleep(args.sleep)

            if sent + failed >= int(args.limit or 0):
                break

    sys.stdout.write(f"replay done sent={sent} failed={failed}\n")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
